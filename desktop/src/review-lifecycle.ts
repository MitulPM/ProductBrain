import { assign, setup } from 'xstate';

export type ReviewScope = Readonly<{
  workspace: string; product: string; subject: string; reviewId: string; authorityEpoch: string;
}>;
export type Basis = Readonly<{ revision: number; dependency: string }>;
export type Pin = Readonly<Basis & { fingerprint: string; choices: readonly string[] }>;
export type Attempt = Readonly<{ id: string; scope: ReviewScope; pin: Pin; choice: string }>;
export type Receipt = Readonly<{ id: string; attempt: Attempt }>;
export type ReviewInput = Readonly<{ scope: ReviewScope; basis: Basis; pending?: Attempt }>;
type Context = {
  scope: ReviewScope; basis: Basis; sequence: number; request?: Basis; pin?: Pin;
  pending?: Attempt; receipt?: Receipt; restorationLocked: boolean;
};
export type ReviewEvent =
  | { type: 'EDIT' | 'REQUEST_PREVIEW' | 'INTERRUPT' | 'CANCEL' | 'TRANSPORT_LOST' | 'RETRY_LOOKUP' | 'REVOKED' }
  | { type: 'BASE_CHANGED'; basis: Basis }
  | { type: 'PREVIEW_READY'; scope: ReviewScope; sequence: number; pin: Pin }
  | { type: 'PREVIEW_BLOCKED'; scope: ReviewScope; sequence: number; basis: Basis }
  | { type: 'CONFIRM'; id: string; choice: string }
  | { type: 'RECEIPT'; receipt: Receipt }
  | { type: 'LOOKUP_UNKNOWN'; attempt: Attempt }
  | { type: 'ATTEMPT_TERMINAL_NOT_COMMITTED'; attempt: Attempt; terminal: 'closed_no_write' };

const key = (value: string) => typeof value === 'string' && /^[A-Za-z0-9:_-]{1,128}$/.test(value);
export const sameScope = (a: ReviewScope, b: ReviewScope) =>
  a.workspace === b.workspace && a.product === b.product && a.subject === b.subject &&
  a.reviewId === b.reviewId && a.authorityEpoch === b.authorityEpoch;
const validScope = (value: ReviewScope) => !!value && key(value.workspace) &&
  key(value.product) && key(value.subject) && key(value.reviewId) && key(value.authorityEpoch);
const validBasis = (value: Basis) => !!value && Number.isSafeInteger(value.revision) &&
  value.revision > 0 && key(value.dependency);
const sameBasis = (a: Basis, b: Basis) => a.revision === b.revision && a.dependency === b.dependency;
const basisOnly = ({revision, dependency}: Basis): Basis => ({revision, dependency});
const copyPin = (pin: Pin): Pin => ({...basisOnly(pin), fingerprint:pin.fingerprint, choices:[...pin.choices]});
const copyAttempt = (attempt: Attempt): Attempt => (
  {id:attempt.id, scope:{...attempt.scope}, pin:copyPin(attempt.pin), choice:attempt.choice}
);
const validPin = (pin: Pin) => validBasis(pin) && key(pin.fingerprint) && Array.isArray(pin.choices) &&
  pin.choices.length > 0 && pin.choices.length <= 32 && pin.choices.every(key) &&
  new Set(pin.choices).size === pin.choices.length;
const validAttempt = (attempt: Attempt) => !!attempt && key(attempt.id) && validScope(attempt.scope) && validPin(attempt.pin) &&
  attempt.pin.choices.includes(attempt.choice);
export const sameAttempt = (a: Attempt, b: Attempt) => validAttempt(a) && validAttempt(b) && a.id === b.id && sameScope(a.scope, b.scope) &&
  sameBasis(a.pin, b.pin) && a.pin.fingerprint === b.pin.fingerprint && a.choice === b.choice &&
  a.pin.choices.length === b.pin.choices.length && a.pin.choices.every((choice, index) => choice === b.pin.choices[index]);

export const reviewLifecycle = setup({
  types: {} as { input: ReviewInput; context: Context; events: ReviewEvent },
  guards: {
    pendingWrongScope: ({context}) => context.restorationLocked,
    havePending: ({context}) => !!context.pending,
    currentPreview: ({context,event}) => event.type === 'PREVIEW_READY' && !!context.request &&
      validScope(event.scope) && sameScope(event.scope, context.scope) && event.sequence === context.sequence && validPin(event.pin) &&
      sameBasis(event.pin, context.request) && sameBasis(event.pin, context.basis),
    currentBlock: ({context,event}) => event.type === 'PREVIEW_BLOCKED' && !!context.request &&
      validScope(event.scope) && validBasis(event.basis) && sameScope(event.scope,context.scope) && event.sequence === context.sequence &&
      sameBasis(event.basis,context.request) && sameBasis(event.basis,context.basis),
    canConfirm: ({context,event}) => event.type === 'CONFIRM' && !context.pending && !!context.pin &&
      key(event.id) && context.pin.choices.includes(event.choice) && sameBasis(context.pin, context.basis),
    basisChanged: ({context,event}) => event.type === 'BASE_CHANGED' && validBasis(event.basis) && !sameBasis(context.basis,event.basis),
    exactReceipt: ({context,event}) => event.type === 'RECEIPT' && !!event.receipt && key(event.receipt.id) &&
      !!context.pending && sameAttempt(event.receipt.attempt,context.pending),
    exactClosedAttempt: ({context,event}) => event.type === 'ATTEMPT_TERMINAL_NOT_COMMITTED' &&
      event.terminal === 'closed_no_write' && !!context.pending && sameAttempt(event.attempt,context.pending),
    exactUnknownAttempt: ({context,event}) => event.type === 'LOOKUP_UNKNOWN' && !!context.pending &&
      sameAttempt(event.attempt,context.pending),
  },
  actions: {
    previewRequest: assign(({context}) => ({sequence:context.sequence+1, request:basisOnly(context.basis), pin:undefined})),
    takePin: assign(({event}) => event.type === 'PREVIEW_READY' ? {pin:copyPin(event.pin)} : {}),
    clearPreview: assign({request:undefined,pin:undefined}),
    updateBasis: assign(({event}) => event.type === 'BASE_CHANGED' ? {basis:basisOnly(event.basis)} : {}),
    startAttempt: assign(({context,event}) => event.type === 'CONFIRM' && context.pin ? {
      pending:{id:event.id,scope:{...context.scope},pin:copyPin(context.pin),choice:event.choice},
    } : {}),
    takeReceipt: assign(({event}) => event.type === 'RECEIPT' ? {
      receipt:{id:event.receipt.id,attempt:copyAttempt(event.receipt.attempt)}, pending:undefined,
      request:undefined, pin:undefined,
    } : {}),
    clearClosed: assign({pending:undefined,request:undefined,pin:undefined}),
    revoke: assign({pending:undefined,receipt:undefined,request:undefined,pin:undefined}),
  },
}).createMachine({
  id:'reviewLifecycle',
  initial:'boot',
  context:({input}) => {
    const scopeValid = validScope(input.scope);
    const basisValid = validBasis(input.basis);
    const pendingValid = input.pending != null && validAttempt(input.pending) &&
      scopeValid && sameScope(input.scope,input.pending.scope);
    return {
      scope:{...input.scope}, basis:basisValid ? basisOnly(input.basis) : {revision:0,dependency:''},
      sequence:0, pending:pendingValid && input.pending ? copyAttempt(input.pending) : undefined,
      restorationLocked:!scopeValid || !basisValid || (input.pending !== undefined && !pendingValid),
    };
  },
  on:{REVOKED:{target:'.locked',actions:'revoke'}},
  states:{
    boot:{always:[{guard:'pendingWrongScope',target:'locked',actions:'revoke'},
      {guard:'havePending',target:'receiptLookup'},{target:'read'}]},
    read:{on:{
      EDIT:'dirty', REQUEST_PREVIEW:{target:'computing',actions:'previewRequest'},
      BASE_CHANGED:{guard:'basisChanged',actions:'updateBasis'},
    }},
    dirty:{on:{
      REQUEST_PREVIEW:{target:'computing',actions:'previewRequest'}, CANCEL:'read',
      BASE_CHANGED:{guard:'basisChanged',target:'stale',actions:['updateBasis','clearPreview']},
    }},
    computing:{on:{
      EDIT:{target:'dirty',actions:'clearPreview'}, INTERRUPT:{target:'dirty',actions:'clearPreview'},
      CANCEL:{target:'dirty',actions:'clearPreview'}, TRANSPORT_LOST:{target:'blocked',actions:'clearPreview'},
      REQUEST_PREVIEW:{target:'computing',actions:'previewRequest'},
      PREVIEW_READY:{guard:'currentPreview',target:'preview',actions:'takePin'},
      PREVIEW_BLOCKED:{guard:'currentBlock',target:'blocked',actions:'clearPreview'},
      BASE_CHANGED:{guard:'basisChanged',target:'stale',actions:['updateBasis','clearPreview']},
    }},
    blocked:{on:{
      EDIT:'dirty', CANCEL:'read', REQUEST_PREVIEW:{target:'computing',actions:'previewRequest'},
      BASE_CHANGED:{guard:'basisChanged',target:'stale',actions:'updateBasis'},
    }},
    preview:{on:{
      EDIT:{target:'dirty',actions:'clearPreview'}, INTERRUPT:{target:'dirty',actions:'clearPreview'},
      CANCEL:{target:'dirty',actions:'clearPreview'},
      BASE_CHANGED:{guard:'basisChanged',target:'stale',actions:['updateBasis','clearPreview']},
      CONFIRM:{guard:'canConfirm',target:'committing',actions:'startAttempt'},
    }},
    stale:{on:{EDIT:'dirty', CANCEL:'read', REQUEST_PREVIEW:{target:'computing',actions:'previewRequest'},
      BASE_CHANGED:{guard:'basisChanged',actions:'updateBasis'}}},
    committing:{on:{
      RECEIPT:{guard:'exactReceipt',target:'recorded',actions:'takeReceipt'},
      ATTEMPT_TERMINAL_NOT_COMMITTED:{guard:'exactClosedAttempt',target:'stale',actions:'clearClosed'},
      TRANSPORT_LOST:'receiptLookup', INTERRUPT:'receiptLookup', CANCEL:'receiptLookup',
      BASE_CHANGED:{guard:'basisChanged',target:'receiptLookup',actions:'updateBasis'},
    }},
    receiptLookup:{on:{
      RECEIPT:{guard:'exactReceipt',target:'recorded',actions:'takeReceipt'},
      ATTEMPT_TERMINAL_NOT_COMMITTED:{guard:'exactClosedAttempt',target:'stale',actions:'clearClosed'},
      LOOKUP_UNKNOWN:{guard:'exactUnknownAttempt',target:'outcomeUnknown'},
      TRANSPORT_LOST:'outcomeUnknown', INTERRUPT:'outcomeUnknown', CANCEL:'outcomeUnknown',
      BASE_CHANGED:{guard:'basisChanged',actions:'updateBasis'},
    }},
    outcomeUnknown:{on:{
      RETRY_LOOKUP:'receiptLookup',
      RECEIPT:{guard:'exactReceipt',target:'recorded',actions:'takeReceipt'},
      ATTEMPT_TERMINAL_NOT_COMMITTED:{guard:'exactClosedAttempt',target:'stale',actions:'clearClosed'},
      BASE_CHANGED:{guard:'basisChanged',actions:'updateBasis'},
    }},
    recorded:{},
    locked:{},
  },
});
