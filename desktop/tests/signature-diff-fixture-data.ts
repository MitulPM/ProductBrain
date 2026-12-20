import type { DiffCase, DiffEvidence, DiffResult, DiffRow } from '../src/signature-diff-model.ts';

export const policy: DiffEvidence = { reference:'firline-policy-v1#text',start_line:2,end_line:2 };
export const billing: DiffEvidence = { reference:'firline-billing-v3#text',start_line:4,end_line:4 };

function compare(id: string, label: string, before: string, after: string, conditions: string[],
  classification: DiffRow['classification'], dependencies: string[]=[], reason: string|null = null): DiffRow {
  const outcome = (text: string): DiffCase => ({
    id,label,cohort:null,conditions,action:'Open an invitation',outcome:text,
    forbidden_effects:['Add a paid seat when a guest comments.'],evidence:[policy],
  });
  return {id,label,before:outcome(before),after:outcome(after),classification,changed_fields:before===after?[]:['outcome'],
    reason,dependencies};
}

export function comparison(revision = 2): DiffResult {
  return {
    state:'diff',product:'firline-disposable',feature:'guest-commenting',base_revision:1,proposal_revision:revision,
    rows:[
      compare('new','New guests','Guests can read, but cannot comment.','Guests can comment.',
        ['Only invitations issued after the policy takes effect.'], 'changed'),
      compare('earlier','Earlier invitations','Earlier guests can read, but cannot comment.',
        revision===2?'Earlier guests can comment.':'Earlier guests keep their existing access.',
        ['Only still-active invitations issued before the policy takes effect.'], revision===2?'changed':'unchanged',
        ['enterprise']),
      compare('paid','Paid editors','Editors still have edit access.','Editors still have edit access.',
        ['Paid editors remain billable on their current plan.'], 'unchanged'),
      compare('enterprise','Enterprise exclusions','The existing contract governs access.','The contract exception has not been resolved.',
        ['Unless the signed enterprise terms bar guest participation.'], 'unknown', [],
        'We have not verified what the restriction covers.'),
    ],
    controls:[{id:'seat',label:'No extra paid seat',case_ids:['new','earlier'],state:'preserved',
      forbidden_effect:'Guest comments must not add a paid seat.',evidence:[billing]}],
    blockers:[{id:'offscreen',kind:'scope',reason:'The signed enterprise exception has not been checked.'}],
    authority:'comparison_only',
  };
}
