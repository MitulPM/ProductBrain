import { House, Layers3, LibraryBig, LogOut, Search, Settings } from 'lucide-react';

const icons = {
  home: House,
  product: Layers3,
  evidence: LibraryBig,
  search: Search,
  settings: Settings,
  quit: LogOut,
} as const;

/** Decorative only: the enclosing control supplies its visible label. */
export function WorkspaceIcon({ name, size = 20 }: {
  name: keyof typeof icons;
  size?: 16 | 20;
}) {
  const Icon = icons[name];
  return <Icon size={size} strokeWidth={1.7} aria-hidden="true" focusable="false" />;
}
