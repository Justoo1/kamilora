/* eslint-disable @typescript-eslint/no-require-imports */
const React = require("react");

// Generic mock icon — renders an <svg> with a data-icon attribute
const createIcon = (name) => {
  const Icon = ({ className }) =>
    React.createElement("svg", { "data-icon": name, className });
  Icon.displayName = name;
  return Icon;
};

// Proxy catches any named import (e.g. Search, Filter, Users …)
const handler = {
  get(target, prop) {
    if (prop in target) return target[prop];
    if (typeof prop !== "string") return undefined;
    const icon = createIcon(prop);
    target[prop] = icon;
    return icon;
  },
};

const mock = new Proxy({ __esModule: true }, handler);
module.exports = mock;
