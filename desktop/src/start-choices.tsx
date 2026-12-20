import React from 'react';

export type StartProfile = 'blank' | 'example';
type StartLayout = 'ledger' | 'tiles';
type StartLabels = {
  title: string; legend: string; blank: string; blankDetail: string; example: string; exampleDetail: string;
};
const copy: StartLabels = {
  title: 'Start with a decision.',
  legend: 'Choose a starting point',
  blank: 'Blank workspace',
  blankDetail: 'Start with your own product. Nothing is imported.',
  example: 'Read-only example',
  exampleDetail: 'See how one change affects guests and existing editors.',
};

export function RecordMark() {
  return <svg viewBox="0 0 28 28" className="record-mark" fill="none" focusable="false" aria-hidden="true">
    <path d="M5 5.5 14 8l9-2.5V22l-9 2.5L5 22V5.5Z M14 8v16.5M8 10.5l3 .9m-3 4 3 .9m6-4.9 3-.9m-3 5 3-.9"
      stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
  </svg>;
}

export function StartChoices({
  value, onChange, disabled = false, layout = 'ledger', labels = copy,
}: {
  value: StartProfile; onChange: (value: StartProfile) => void; disabled?: boolean;
  layout?: StartLayout; labels?: StartLabels;
}) {
  const options = [
    { id: 'blank' as const, name: labels.blank, detail: labels.blankDetail },
    { id: 'example' as const, name: labels.example, detail: labels.exampleDetail },
  ];
  return <div className={`welcome-start welcome-start--${layout}`}>
    <h1 id="title">{labels.title}</h1>
    <fieldset className="welcome-choices" disabled={disabled}>
      <legend>{labels.legend}</legend>
      <div className="welcome-options">
        {options.map(option => <label className="welcome-option" key={option.id}>
          <input type="radio" name="profile" checked={value === option.id} onChange={() => onChange(option.id)} />
          <span className="welcome-option-copy"><strong>{option.name}</strong><span>{option.detail}</span></span>
        </label>)}
      </div>
    </fieldset>
  </div>;
}
