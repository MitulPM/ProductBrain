import type { AnchorHTMLAttributes, Ref } from "react";
import { Link } from "react-router-dom";
export function WorkspaceLink({href,state,replace,...props}:AnchorHTMLAttributes<HTMLAnchorElement> & {state?:unknown;replace?:boolean;ref?:Ref<HTMLAnchorElement>}) {
  return props.download===undefined && href?.startsWith("/") && !href.startsWith("//")
    ? <Link to={href} state={state} replace={replace} {...props}/> : <a href={href} {...props}/>;
}
