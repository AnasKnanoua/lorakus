/** La même fabrique, pour le développement et les tests. */
import { jsxDEV as jsxOf } from "react/jsx-dev-runtime";

import { shown } from "./spaces";

export type { JSX } from "react/jsx-dev-runtime";
export { Fragment } from "react/jsx-dev-runtime";

export const jsxDEV: typeof jsxOf = (type, props, key, isStatic, source, self) =>
  jsxOf(type, shown(type, props), key, isStatic, source, self);
