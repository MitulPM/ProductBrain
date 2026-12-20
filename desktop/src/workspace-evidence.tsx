import React, { useCallback, useRef, useState } from 'react';
import { EvidenceLibrary, type EvidenceLibraryProps, type EvidenceLocator, type EvidenceSnapshot } from './evidence-library';
import { locatorKey } from './evidence-library-model';
import type { PinnedEvidence } from './read-first-canvas-model';
import { EvidenceReader, readExactEvidence, type OpenedEvidence } from './evidence';

type Props = {
  product: string; onReturn: () => void; callerLabel: string; citation?: EvidenceLocator; expectedSource?: string;
  onCompareSavedCase?: (locator:PinnedEvidence)=>void; compareUnavailable?: string;
};

const limit = 32;

// The only records here were explicitly opened/attached through this owner-native reader.
// This is a bounded list for this visit, not a catalog, filesystem search or case projection.
export function WorkspaceEvidence(props: Props) {
  return <OwnerEvidence key={JSON.stringify([props.product,props.expectedSource ?? null,props.citation ?? null])} {...props} />;
}

function OwnerEvidence({ product, onReturn, callerLabel, citation, expectedSource, onCompareSavedCase, compareUnavailable }: Props) {
  const [snapshot, setSnapshot] = useState<EvidenceSnapshot>();
  const known = useRef(new Map<string, OpenedEvidence>());
  const register = useCallback((source: OpenedEvidence) => {
    const key = locatorKey(source);
    const current = known.current.get(key);
    if (current?.caption === source.caption && current.source_id === source.source_id && current.prior === source.prior) return;
    known.current.delete(key);
    known.current.set(key, source);
    if (known.current.size > limit) {
      const oldest = known.current.keys().next();
      if (!oldest.done) known.current.delete(oldest.value);
    }
    setSnapshot(toSnapshot([...known.current.values()]));
  }, []);

  const refresh: NonNullable<EvidenceLibraryProps['refresh']> = async signal => {
    const verified: OpenedEvidence[] = [];
    let interrupted = false;
    for (const source of [...known.current.values()]) {
      if (signal.aborted) return { status:'unavailable' };
      const result = await readExactEvidence({ reference: source.reference, startLine:source.startLine, endLine:source.endLine }, source.source_id);
      if (signal.aborted) return { status:'unavailable' };
      // A specific owner response outranks a transient connection failure from
      // another source. Only a completely verified list may replace the snapshot.
      if (result.state === 'unavailable') { interrupted = true; continue; }
      if (result.state !== 'passage') return { status:'inaccessible' };
      const {reference, source_id, caption, prior} = result.exact.source;
      verified.push({...source,reference,source_id,caption,prior});
    }
    if (interrupted) return { status:'unavailable' };
    return { status:'ready', snapshot:toSnapshot(verified, new Date().toISOString()) };
  };
  return <EvidenceLibrary authorityKey={product} snapshot={snapshot}
    scopeLabel="Only sources opened or attached here. Up to 32, for this view only."
    refresh={snapshot ? refresh : undefined} initialCitation={citation} callerLabel={callerLabel} onReturn={onReturn}
    renderReader={({ citation: target, correction, onClose, returnLabel, refreshing }) => <EvidenceReader
      citation={target} correction={correction}
      expectedSource={expectedSource ?? (target ? known.current.get(locatorKey(target))?.source_id : undefined)}
      onCompareSavedCase={refreshing ? undefined : onCompareSavedCase} compareUnavailable={compareUnavailable}
      readOnly={Boolean(citation)} onOpened={register} onClose={onClose} returnLabel={returnLabel} />} />;
}

function toSnapshot(sources: readonly OpenedEvidence[], lastChecked?: string): EvidenceSnapshot {
  return {lastChecked, rows: [...sources].reverse().map(source => ({
    reference:source.reference, startLine:source.startLine, endLine:source.endLine, title:source.caption, source:'Local attachment', corrects:source.prior ?? undefined,
  }))};
}
