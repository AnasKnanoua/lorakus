/**
 * Fabrique des éléments de l'application (`jsxImportSource`, vite.config.ts et tsconfig.json) : celle
 * de React, avec les espaces insécables du français en plus. C'est le seul endroit par où passe tout
 * texte affiché, celui du serveur compris. Les données ne changent pas : champs, envois et copie
 * gardent le texte d'origine.
 */
import { jsx as jsxOf, jsxs as jsxsOf } from "react/jsx-runtime";

import { shown } from "./spaces";

export type { JSX } from "react/jsx-runtime";
export { Fragment } from "react/jsx-runtime";

export const jsx: typeof jsxOf = (type, props, key) => jsxOf(type, shown(type, props), key);
export const jsxs: typeof jsxsOf = (type, props, key) => jsxsOf(type, shown(type, props), key);
