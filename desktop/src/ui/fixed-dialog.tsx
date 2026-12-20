import type { ComponentProps, ReactNode } from 'react';
import * as Dialog from '@radix-ui/react-dialog';
import './fixed-dialog.css';

export const FixedDialogRoot = Dialog.Root;
export const FixedDialogTrigger = Dialog.Trigger;

type ContentProps = Pick<ComponentProps<typeof Dialog.Content>,
  'onOpenAutoFocus'|'onCloseAutoFocus'|'onEscapeKeyDown'|'onPointerDownOutside'>;
type Props = ContentProps & {
  title:string;
  description:string;
  className?:string;
  children:ReactNode;
};

/** Owned dialog composition. Layout changes in CSS, never by replacing the focused view. */
export function FixedDialog({title,description,className,children,...triggers}:Props) {
  return <Dialog.Portal>
    <Dialog.Overlay className="pb-dialog__overlay" />
    <Dialog.Content className={['pb-dialog__content', className].filter(Boolean).join(' ')}
      {...triggers}>
      <Dialog.Title>{title}</Dialog.Title>
      <Dialog.Description>{description}</Dialog.Description>
      {children}
    </Dialog.Content>
  </Dialog.Portal>;
}
