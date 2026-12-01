export function downloadJson(value: unknown, filename: string) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], {type:"application/json"}));
  const link = Object.assign(document.createElement("a"), {href:url, download:filename});
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url),1000);
}

export function copyText(text: string) {
  return navigator.clipboard.writeText(text);
}
