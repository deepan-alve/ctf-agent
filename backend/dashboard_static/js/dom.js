// Preact without a build step. Text always becomes a text node, so nothing a
// challenge server prints into a trace can turn into markup.
import { h, render, Component, Fragment } from "./vendor/preact.js";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "./vendor/hooks.js";

const tag = (name) => (props, ...kids) =>
  props === null || typeof props !== "object" || Array.isArray(props) || "__k" in props
    ? h(name, null, props, ...kids)
    : h(name, props, ...kids);

export const el = new Proxy({}, { get: (_, name) => tag(name) });
export { h, render, Component, Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState };
