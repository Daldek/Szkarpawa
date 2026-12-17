// Nogat GUI kit: the API page of a REST server (AGI-6.12, ECO-119).
// nogat-api-docs.html is the whole page: a server answers it at /api/v1/docs/ with this module
// and nogat-api-docs.css beside it, and <nogat-api-docs openapi="../openapi.json"> draws the
// server's OpenAPI document (AGI-6.2), found by that relative address, so one page reads right
// behind any prefix. It shows the title, version and description of the document's `info`,
// then the operations by tag, each with its method, path, summary, description, access,
// parameters, request body, responses with their error codes, examples and operationId;
// `#<operationId>` opens one, and a filter narrows the list. It calls no operation and asks
// nothing but the document, of the page's own server. No string of the document is read as
// HTML: each becomes a text node, and a link only an http or https address. No shadow DOM:
// nogat-api-docs.css styles it in both themes without tokens.css.
// Copy this file byte for byte (DEV-15.6); change it in Nogat design/kit/.

/** The page's words, in Polish (DEV-15.2); `element.texts` takes others over them. */
export const API_DOCS_TEXTS = {
  pageTitle: "{title} {version}: API",
  untitled: "API",
  loading: "Wczytywanie dokumentu OpenAPI…",
  failed: "Nie udało się wczytać dokumentu OpenAPI: {reason}.",
  httpStatus: "serwer odpowiedział {status}",
  network: "brak połączenia z serwerem",
  notJson: "odpowiedź nie jest JSON-em",
  notOpenapi: "to nie jest dokument OpenAPI 3",
  document: "Dokument OpenAPI",
  base: "Adres API",
  licence: "Licencja",
  contact: "Kontakt",
  termsOfService: "Warunki korzystania",
  more: "Więcej",
  schemes: "Uwierzytelnianie",
  skip: "Przejdź do operacji",
  toc: "Spis operacji",
  filter: "Filtruj operacje",
  filterHint: "metoda, ścieżka, opis",
  filterKey: "Klawisz / przenosi do filtru",
  count: "Operacje: {total}",
  matching: "Pasujące: {shown} z {total}",
  none: "Żadna operacja nie pasuje do filtru.",
  untagged: "Pozostałe",
  operationId: "operationId",
  address: "Adres",
  deprecated: "przestarzałe",
  key: "klucz",
  keyTitle: "Wymaga uwierzytelnienia",
  access: "Dostęp",
  or: " albo ",
  apiKeyHeader: "klucz w nagłówku {name}",
  apiKeyQuery: "klucz w parametrze zapytania {name}",
  apiKeyCookie: "klucz w ciasteczku {name}",
  httpScheme: "nagłówek Authorization: {scheme}",
  parameters: "Parametry",
  body: "Treść żądania",
  bodyRequired: "wymagana",
  responses: "Odpowiedzi",
  defaultResponse: "inne",
  headers: "Nagłówki",
  codes: "Kody błędów",
  schema: "Schemat",
  schemaJson: "Schemat JSON",
  example: "Przykład",
  required: "wymagane",
  requires: "wymagane: {names}",
  readOnly: "tylko w odpowiedzi",
  writeOnly: "tylko w żądaniu",
  allowed: "Dozwolone",
  constant: "Stała",
  default: "Domyślnie",
  range: "Zakres",
  length: "Długość",
  items: "Elementów",
  unique: "Bez powtórzeń",
  pattern: "Wzorzec",
  multipleOf: "Wielokrotność",
  otherFields: "inne pola",
  oneOf: "Dokładnie jeden z wariantów:",
  anyOf: "Co najmniej jeden z wariantów:",
  allOf: "Wszystkie warianty naraz:",
  variant: "Wariant {n}",
  any: "dowolny",
  never: "żaden",
  recursive: "{name}, jak wyżej",
};

const METHODS = ["get", "put", "post", "delete", "options", "head", "patch", "trace"];
// A Markdown link to an http or https address (one level of parentheses in it), or a bare one.
const LINK =
  /\[([^\]\n]+)\]\((https?:\/\/[^\s()]+(?:\([^\s()]*\)[^\s()]*)*)\)|https?:\/\/[^\s<>"'`]+/g;
const INLINE_LIMIT = 100;
const DEPTH_LIMIT = 12;
let counter = 0;

const isObject = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const list = (value) => (Array.isArray(value) ? value : []);
const own = (value, key) => (isObject(value) && Object.hasOwn(value, key) ? value[key] : undefined);
const str = (value) => (typeof value === "string" ? value : "");
const entriesOf = (value) => (isObject(value) ? Object.entries(value) : []);

/**
 * A template with its `{name}` placeholders replaced by `values`, in one pass, so a value is
 * never read as a placeholder.
 *
 * @param {string} template the words
 * @param {object} values the values by name
 * @returns {string} the text
 */
function fill(template, values) {
  return String(template).replace(/\{(\w+)\}/g, (whole, name) =>
    Object.hasOwn(values, name) ? String(values[name]) : whole,
  );
}

/**
 * An address to link, or null unless it is http or https.
 *
 * @param {unknown} address the address as written
 * @param {string} [base] what a relative address resolves against; without it, none is taken
 * @returns {string|null} the absolute address
 */
function web(address, base) {
  let url;
  try {
    url = base === undefined ? new URL(String(address)) : new URL(String(address), base);
  } catch {
    return null;
  }
  return url.protocol === "http:" || url.protocol === "https:" ? url.href : null;
}

/** Append the parts that are something: no null, undefined or empty text. */
function put(parent, ...parts) {
  parent.append(...parts.filter((part) => part !== null && part !== undefined && part !== ""));
  return parent;
}

function el(tag, className, ...parts) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  return put(node, ...parts);
}

const code = (text) => el("code", null, text);
const label = (text) => el("span", "nogat-api-label", text);

/** A value as a constraint shows it: a string as it is, any other value as JSON. */
function shown(value) {
  if (typeof value === "string") return value === "" ? '""' : value;
  return JSON.stringify(value) ?? String(value);
}

function link(href, text) {
  const anchor = el("a", null, text);
  anchor.href = href;
  anchor.target = "_blank";
  anchor.rel = "noopener noreferrer";
  return anchor;
}

/** A line of text with its http and https addresses, bare or as `[text](address)`, linked. */
function linked(parent, line) {
  let at = 0;
  for (const match of line.matchAll(LINK)) {
    const [whole, text, target] = match;
    let address = target ?? whole;
    let end = match.index + whole.length;
    if (target === undefined) {
      // A bare address leaves the sentence's punctuation, and a ")" it did not open.
      let trimmed = address.replace(/[.,;:!?'"\]]+$/, "");
      while (trimmed.endsWith(")") && trimmed.split("(").length < trimmed.split(")").length) {
        trimmed = trimmed.slice(0, -1).replace(/[.,;:!?'"\]]+$/, "");
      }
      end -= address.length - trimmed.length;
      address = trimmed;
    }
    const href = web(address);
    if (!href) continue;
    parent.append(line.slice(at, match.index), link(href, text ?? address));
    at = end;
  }
  parent.append(line.slice(at));
}

/**
 * A description as text: no Markdown is parsed, but a blank line starts a paragraph, a line
 * break stays and an http or https address becomes a link.
 *
 * @param {unknown} value the description
 * @returns {HTMLElement|null} the paragraphs, null for no text
 */
function prose(value) {
  const blocks = str(value)
    .replace(/\r\n?/g, "\n")
    .split(/\n[ \t]*\n/)
    .map((block) => block.trim())
    .filter(Boolean);
  if (!blocks.length) return null;
  const box = el("div", "nogat-api-prose");
  for (const block of blocks) {
    const paragraph = el("p");
    block.split("\n").forEach((line, index) => {
      if (index) paragraph.append(el("br"));
      linked(paragraph, line);
    });
    box.append(paragraph);
  }
  return box;
}

const folded = (text) =>
  String(text).toLowerCase().normalize("NFD").replace(/\p{M}/gu, "").replace(/ł/g, "l");

const slug = (text) => folded(text).replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");

/**
 * The value a local `$ref` points to in the document, or undefined.
 *
 * @param {object} root the document
 * @param {unknown} ref a JSON Pointer in a URI fragment, e.g. `#/components/schemas/Result`
 * @returns {unknown} the value
 */
function pointer(root, ref) {
  if (typeof ref !== "string" || !ref.startsWith("#")) return undefined;
  if (ref === "#") return root;
  if (!ref.startsWith("#/")) return undefined;
  let node = root;
  for (const raw of ref.slice(2).split("/")) {
    let key;
    try {
      key = decodeURIComponent(raw).replace(/~1/g, "/").replace(/~0/g, "~");
    } catch {
      return undefined;
    }
    if (Array.isArray(node)) node = /^\d+$/.test(key) ? node[Number(key)] : undefined;
    else node = own(node, key);
    if (node === undefined) return undefined;
  }
  return node;
}

function jsonType(value) {
  if (value === null) return "null";
  if (Array.isArray(value)) return "array";
  if (typeof value === "number") return Number.isInteger(value) ? "integer" : "number";
  return typeof value;
}

/** The custom element `<nogat-api-docs>`. */
export class NogatApiDocs extends HTMLElement {
  static observedAttributes = ["openapi"];

  constructor() {
    super();
    this._id = `nogat-api-docs-${++counter}`;
    this._texts = API_DOCS_TEXTS;
    this._doc = null;
    this._url = null;
    this._loads = 0;
    this._onHash = () => this._reveal(this._hash(), true);
    this._onKey = (event) => {
      if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey) return;
      const target = event.target;
      const typing =
        target instanceof HTMLElement &&
        (target.isContentEditable || target.closest("input, textarea, select"));
      if (typing || !this._input?.isConnected) return;
      event.preventDefault();
      this._input.focus();
    };
  }

  /** @returns {object} the words in use */
  get texts() {
    return this._texts;
  }

  /** @param {object} value words by the keys of API_DOCS_TEXTS, over them */
  set texts(value) {
    this._texts = { ...API_DOCS_TEXTS, ...value };
    if (this._doc) this.render();
  }

  connectedCallback() {
    window.addEventListener("hashchange", this._onHash);
    document.addEventListener("keydown", this._onKey);
    if (!this._doc && !this._loads) this.load();
  }

  disconnectedCallback() {
    window.removeEventListener("hashchange", this._onHash);
    document.removeEventListener("keydown", this._onKey);
  }

  attributeChangedCallback(name, before, after) {
    if (this.isConnected && before !== after) this.load();
  }

  /** Ask the page's server for the document at `openapi` and draw it, or say why not. */
  async load() {
    const turn = ++this._loads;
    const T = this._texts;
    const url = web(this.getAttribute("openapi") ?? "../openapi.json", document.baseURI);
    this._message(T.loading, "status");
    let doc;
    let reason = url ? null : T.network;
    let address = url;
    if (url) {
      try {
        const response = await fetch(url, {
          credentials: "same-origin",
          cache: "no-cache",
          headers: { Accept: "application/json" },
        });
        address = response.url || url;
        if (!response.ok) reason = fill(T.httpStatus, { status: response.status });
        else doc = JSON.parse(await response.text());
      } catch (error) {
        reason = error instanceof SyntaxError ? T.notJson : T.network;
      }
    }
    if (turn !== this._loads) return;
    const usable = isObject(doc) && /^3\./.test(str(doc.openapi)) && isObject(doc.paths);
    if (!reason && !usable) reason = T.notOpenapi;
    if (reason) {
      this._doc = null;
      this._message(fill(T.failed, { reason }), "alert", address);
      return;
    }
    this._doc = doc;
    this._url = address;
    this.render();
  }

  _message(text, role, address) {
    const box = el("p", "nogat-api-message", text);
    box.setAttribute("role", role);
    const href = address ? web(address) : null;
    if (href) box.append(" ", link(href, this._texts.document));
    this.replaceChildren(box);
  }

  /** Draw the document: its header, the filter and the operations by tag. */
  render() {
    const doc = this._doc;
    if (!doc) return;
    const T = this._texts;
    const info = isObject(doc.info) ? doc.info : {};
    const title = str(info.title) || T.untitled;
    document.title = fill(T.pageTitle, { title, version: str(info.version) }).trim();
    this._used = new Set(["filter", "main", "count"].map((part) => `${this._id}-${part}`));
    this._servers = this._serverUrls();
    this._groups = this._collect();
    this._entries = this._groups.flatMap((group) => group.entries);
    this._byId = new Map(this._entries.map((entry) => [entry.id, entry]));

    const skip = el("a", "nogat-api-skip", T.skip);
    skip.href = `#${this._id}-main`;
    const layout = el("div", "nogat-api-layout", this._nav(), this._main());
    this.replaceChildren(skip, this._header(info, title), layout);
    this._filter("");
    if (this._hash()) this._reveal(this._hash(), false);
  }

  _hash() {
    const raw = location.hash.slice(1);
    try {
      return decodeURIComponent(raw);
    } catch {
      return raw;
    }
  }

  _unique(wanted) {
    const base = wanted || "operation";
    let id = base;
    for (let n = 2; this._used.has(id); n += 1) id = `${base}-${n}`;
    this._used.add(id);
    return id;
  }

  /** `$ref`s followed, the referring object's own keys over the target's (OpenAPI 3.1). */
  _resolve(value) {
    let name = null;
    let target = value;
    const seen = new Set();
    while (isObject(value) && typeof value.$ref === "string") {
      const found = seen.has(value) ? undefined : pointer(this._doc, value.$ref);
      if (found === undefined) return { value: undefined, name, target: value, broken: value.$ref };
      seen.add(value);
      if (name === null) {
        const last = value.$ref.split("/").pop() ?? "";
        name = decodeURIComponent(last).replace(/~1/g, "/").replace(/~0/g, "~");
      }
      const { $ref, ...siblings } = value;
      target = found;
      value = isObject(found) && Object.keys(siblings).length ? { ...found, ...siblings } : found;
    }
    return { value, name, target, broken: null };
  }

  _serverUrls() {
    let servers = list(this._doc.servers).filter((server) => str(own(server, "url")));
    if (!servers.length) servers = [{ url: "/" }];
    return servers.map((server) => {
      const url = server.url.replace(/\{([^}]+)\}/g, (whole, name) => {
        const variable = own(server.variables, name);
        return variable?.default === undefined ? whole : String(variable.default);
      });
      return {
        url: (web(url, this._url) ?? url).replace(/\/+$/, ""),
        description: str(server.description),
      };
    });
  }

  /** The operations by tag: the document's tags in their order, then the others. */
  _collect() {
    const groups = new Map();
    for (const tag of list(this._doc.tags)) {
      if (str(own(tag, "name")) && !groups.has(tag.name)) {
        groups.set(tag.name, { name: tag.name, tag, entries: [] });
      }
    }
    const untagged = { name: this._texts.untagged, tag: null, entries: [] };
    const operations = [];
    for (const [path, raw] of Object.entries(this._doc.paths)) {
      const item = this._resolve(raw).value;
      for (const method of METHODS) {
        const op = own(item, method);
        if (!isObject(op)) continue;
        const tag = list(op.tags).find((name) => str(name));
        if (tag !== undefined && !groups.has(tag)) {
          groups.set(tag, { name: tag, tag: null, entries: [] });
        }
        const group = tag === undefined ? untagged : groups.get(tag);
        const entry = { method, path, item, op, group };
        group.entries.push(entry);
        operations.push(entry);
      }
    }
    // An operationId keeps its link before a made-up id takes it.
    for (const entry of operations) {
      const id = str(entry.op.operationId).trim().replace(/\s+/g, "_");
      if (id && !this._used.has(id)) {
        entry.id = id;
        this._used.add(id);
      }
    }
    for (const entry of operations) {
      entry.id ??= this._unique(slug(`${entry.method}-${entry.path}`));
    }
    const found = [...groups.values(), untagged].filter((group) => group.entries.length);
    for (const group of found) group.id = this._unique(`tag-${slug(group.name)}`);
    return found;
  }

  _header(info, title) {
    const T = this._texts;
    const heading = el("h1", "nogat-api-title", el("span", null, title));
    if (str(info.version)) heading.append(" ", el("span", "nogat-api-version", info.version));
    const header = el("header", "nogat-api-header", heading);
    if (str(info.summary)) header.append(el("p", "nogat-api-lead", info.summary));
    put(header, prose(info.description));
    const meta = el("dl", "nogat-api-meta");
    const row = (term, ...values) => {
      const shownValues = values.filter((value) => value !== null && value !== "");
      if (!shownValues.length) return;
      const dd = el("dd");
      shownValues.forEach((value, index) => put(dd, index ? "; " : null, value));
      meta.append(el("dt", null, term), dd);
    };
    row(
      T.base,
      ...this._servers.map(({ url, description }) =>
        el("span", null, code(url), description ? ` (${description})` : null),
      ),
    );
    const source = web(this._url);
    if (source) {
      const name = source.split(/[?#]/)[0].split("/").pop() || source;
      const version = ` · OpenAPI ${str(this._doc.openapi)}`;
      row(T.document, el("span", null, link(source, name), version));
    }
    const licence = own(info, "license");
    if (isObject(licence)) {
      const name = str(licence.name) || str(licence.identifier);
      const href = web(licence.url);
      row(T.licence, href ? link(href, name || href) : name);
    }
    const contact = own(info, "contact");
    if (isObject(contact)) {
      const href = web(contact.url);
      row(T.contact, str(contact.name), str(contact.email), href ? link(href, href) : null);
    }
    const terms = web(info.termsOfService);
    if (terms) row(T.termsOfService, link(terms, terms));
    row(T.more, this._external(this._doc.externalDocs));
    row(
      T.schemes,
      ...entriesOf(own(this._doc.components, "securitySchemes")).map(([name, raw]) => {
        const description = str(own(this._resolve(raw).value, "description"));
        const words = `: ${this._scheme(name)}`;
        return el("span", null, code(name), words, description && `. ${description}`);
      }),
    );
    if (meta.childElementCount) header.append(meta);
    return header;
  }

  _external(docs) {
    const href = web(own(docs, "url"));
    return href ? link(href, str(docs.description) || href) : null;
  }

  _nav() {
    const T = this._texts;
    const input = el("input", "nogat-api-filter");
    input.type = "search";
    input.id = `${this._id}-filter`;
    input.placeholder = T.filterHint;
    input.autocomplete = "off";
    input.spellcheck = false;
    input.title = T.filterKey;
    input.setAttribute("aria-keyshortcuts", "/");
    input.addEventListener("input", () => this._filter(input.value));
    input.addEventListener("keydown", (event) => {
      if (event.key !== "Escape" || !input.value) return;
      event.preventDefault();
      input.value = "";
      this._filter("");
    });
    const caption = el("label", "nogat-api-filter-label", T.filter);
    caption.htmlFor = input.id;
    this._input = input;
    this._count = el("p", "nogat-api-count");
    this._count.id = `${this._id}-count`;
    this._count.setAttribute("role", "status");
    input.setAttribute("aria-describedby", this._count.id);
    const toc = el("ul", "nogat-api-toc");
    for (const group of this._groups) {
      const operations = el("ul");
      for (const entry of group.entries) {
        const anchor = el(
          "a",
          null,
          el("span", "nogat-api-method", entry.method.toUpperCase()),
          el("span", "nogat-api-toc-path", entry.path),
        );
        anchor.href = `#${encodeURIComponent(entry.id)}`;
        anchor.dataset.method = entry.method;
        if (str(entry.op.summary)) anchor.title = entry.op.summary;
        anchor.addEventListener("click", () => this._reveal(entry.id, true));
        entry.tocItem = el("li", null, anchor);
        operations.append(entry.tocItem);
      }
      const anchor = el("a", "nogat-api-toc-tag", group.name);
      anchor.href = `#${encodeURIComponent(group.id)}`;
      group.tocItem = el("li", null, anchor, operations);
      toc.append(group.tocItem);
    }
    const nav = el("nav", "nogat-api-nav", caption, input, this._count, toc);
    nav.setAttribute("aria-label", T.toc);
    return nav;
  }

  _main() {
    const main = el("main", "nogat-api-main");
    main.id = `${this._id}-main`;
    main.tabIndex = -1;
    for (const group of this._groups) {
      const heading = el("h2", null, group.name);
      heading.id = `${group.id}-title`;
      const section = el("section", "nogat-api-group", heading);
      section.id = group.id;
      section.setAttribute("aria-labelledby", heading.id);
      if (group.tag) {
        put(section, prose(group.tag.description), this._external(group.tag.externalDocs));
      }
      for (const entry of group.entries) section.append(this._operation(entry));
      group.section = section;
      main.append(section);
    }
    this._none = el("p", "nogat-api-none", this._texts.none);
    main.append(this._none);
    return main;
  }

  _operation(entry) {
    const T = this._texts;
    const { op, method, path } = entry;
    const head = el(
      "h3",
      "nogat-api-op-head",
      el("span", "nogat-api-method", method.toUpperCase()),
      el("code", "nogat-api-path", path),
      str(op.summary) && el("span", "nogat-api-op-summary", op.summary),
    );
    if (op.deprecated === true) {
      head.append(el("span", "nogat-api-flag nogat-api-deprecated", T.deprecated));
    }
    entry.access = this._access(op);
    if (entry.access) {
      const flag = el("span", "nogat-api-flag", T.key);
      flag.title = T.keyTitle;
      head.append(flag);
    }
    const summary = el("summary", null, head);
    const details = el("details", "nogat-api-op", summary);
    details.id = entry.id;
    details.dataset.method = method;
    details.addEventListener("toggle", () => {
      if (details.open) this._fill(entry);
    });
    entry.details = details;
    entry.summary = summary;
    const words = [method, path, entry.id, str(op.operationId), str(op.summary), entry.group.name];
    entry.words = folded(words.join(" "));
    return details;
  }

  _filter(query) {
    const T = this._texts;
    const terms = folded(query).split(/\s+/).filter(Boolean);
    let shownCount = 0;
    for (const group of this._groups) {
      let any = false;
      for (const entry of group.entries) {
        const match = terms.every((term) => entry.words.includes(term));
        entry.details.hidden = !match;
        entry.tocItem.hidden = !match;
        if (match) shownCount += 1;
        any ||= match;
      }
      group.section.hidden = !any;
      group.tocItem.hidden = !any;
    }
    const total = this._entries.length;
    this._count.textContent = terms.length
      ? fill(T.matching, { shown: shownCount, total })
      : fill(T.count, { total });
    this._none.hidden = shownCount > 0;
  }

  _reveal(id, focus) {
    const entry = this._byId?.get(id);
    if (!entry) return;
    if (entry.details.hidden) {
      this._input.value = "";
      this._filter("");
    }
    this._fill(entry);
    entry.details.open = true;
    entry.details.scrollIntoView({ block: "start" });
    if (focus) entry.summary.focus({ preventScroll: true });
  }

  /** The body of an operation, drawn the first time it opens. */
  _fill(entry) {
    if (entry.filled) return;
    entry.filled = true;
    const T = this._texts;
    const { op, path } = entry;
    const meta = el("p", "nogat-api-op-meta");
    if (str(op.operationId)) {
      const anchor = el("a", null, code(op.operationId));
      anchor.href = `#${encodeURIComponent(entry.id)}`;
      meta.append(label(`${T.operationId}: `), anchor, " · ");
    }
    meta.append(label(`${T.address}: `), code(`${this._servers[0].url}${path}`));
    const body = el("div", "nogat-api-op-body", meta, prose(op.description));
    if (entry.access) {
      body.append(el("p", "nogat-api-access", label(`${T.access}: `), entry.access));
    }
    const more = this._external(op.externalDocs);
    if (more) body.append(el("p", null, more));
    put(body, this._parameters(entry), this._body(op), this._responses(op));
    entry.details.append(body);
  }

  _access(op) {
    const given = Array.isArray(op.security) ? op.security : this._doc.security;
    const requirements = list(given).filter(isObject);
    if (!requirements.length || requirements.some((each) => !Object.keys(each).length)) {
      return null;
    }
    return requirements
      .map((each) => Object.keys(each).map((name) => this._scheme(name)).join(" + "))
      .join(this._texts.or);
  }

  _scheme(name) {
    const T = this._texts;
    const scheme = this._resolve(own(own(this._doc.components, "securitySchemes"), name)).value;
    if (!isObject(scheme)) return name;
    if (scheme.type === "apiKey") {
      const words = { header: T.apiKeyHeader, query: T.apiKeyQuery, cookie: T.apiKeyCookie };
      const template = own(words, scheme.in);
      return template ? fill(template, { name: str(scheme.name) }) : name;
    }
    if (scheme.type === "http") {
      const word = str(scheme.scheme);
      return fill(T.httpScheme, { scheme: word.charAt(0).toUpperCase() + word.slice(1) });
    }
    return `${str(scheme.type) || name} (${name})`;
  }

  _section(title, ...parts) {
    return el("section", "nogat-api-part", el("h4", null, title), ...parts);
  }

  _parameters(entry) {
    const found = [];
    const index = new Map();
    for (const raw of [...list(entry.item.parameters), ...list(entry.op.parameters)]) {
      const parameter = this._resolve(raw).value;
      if (!str(own(parameter, "name"))) continue;
      const key = `${str(parameter.in)}\n${parameter.name}`;
      if (index.has(key)) {
        found[index.get(key)] = parameter;
      } else {
        index.set(key, found.length);
        found.push(parameter);
      }
    }
    if (!found.length) return null;
    const fields = found.map((parameter) => {
      let schema = parameter.schema;
      let examples = this._exampleValues(parameter);
      if (schema === undefined) {
        const media = Object.values(isObject(parameter.content) ? parameter.content : {})[0];
        schema = own(media, "schema");
        if (!examples.length && isObject(media)) examples = this._exampleValues(media);
      }
      return {
        name: parameter.name,
        place: str(parameter.in),
        schema,
        required: parameter.required === true || parameter.in === "path",
        deprecated: parameter.deprecated === true,
        description: parameter.description,
        examples,
      };
    });
    return this._section(this._texts.parameters, this._fields(fields, []));
  }

  _body(op) {
    const T = this._texts;
    const body = this._resolve(op.requestBody).value;
    if (!isObject(body)) return null;
    const title = el("h4", null, T.body);
    if (body.required === true) {
      title.append(" ", el("span", "nogat-api-required", T.bodyRequired));
    }
    const part = el("section", "nogat-api-part", title, prose(body.description));
    for (const [type, media] of entriesOf(body.content)) {
      if (isObject(media)) part.append(this._media(type, media, true, true));
    }
    return part;
  }

  _responses(op) {
    const T = this._texts;
    const box = el("dl", "nogat-api-responses");
    let firstSuccess = true;
    for (const [status, raw] of entriesOf(op.responses)) {
      const response = this._resolve(raw).value;
      if (!isObject(response)) continue;
      const word = status === "default" ? T.defaultResponse : status;
      const badge = el("span", "nogat-api-status", word);
      badge.dataset.class = /^[1-5]/.test(status) ? status.charAt(0) : "0";
      const dd = el("dd", null, prose(response.description));
      const codes = /^[45]/.test(status) || status === "default" ? this._codes(response) : [];
      if (codes.length) {
        const line = el("p", "nogat-api-codes", label(`${T.codes}: `));
        codes.forEach((value, index) => put(line, index ? ", " : null, code(value)));
        dd.append(line);
      }
      const headers = entriesOf(response.headers).map(([name, rawHeader]) => {
        const header = this._resolve(rawHeader).value;
        return {
          name,
          schema: own(header, "schema"),
          required: own(header, "required") === true,
          description: own(header, "description"),
          examples: isObject(header) ? this._exampleValues(header) : [],
        };
      });
      if (headers.length) dd.append(el("p", "nogat-api-sub", T.headers), this._fields(headers, []));
      const success = /^2/.test(status) && firstSuccess;
      if (/^2/.test(status)) firstSuccess = false;
      for (const [type, media] of entriesOf(response.content)) {
        if (isObject(media)) dd.append(this._media(type, media, false, success));
      }
      box.append(el("dt", null, badge), dd);
    }
    return box.childElementCount ? this._section(T.responses, box) : null;
  }

  /**
   * The error codes a response names: those of its examples, and the `code` its schema fixes
   * (`const`, or an `enum` of a schema of its own: a shared problem schema lists every code).
   */
  _codes(response) {
    const found = [];
    const add = (value) => {
      if (str(value) && !found.includes(value)) found.push(value);
    };
    for (const [, media] of entriesOf(response.content)) {
      if (!isObject(media)) continue;
      for (const value of this._exampleValues(media)) add(own(value, "code"));
      const shared = typeof own(media.schema, "$ref") === "string";
      const schema = this._resolve(media.schema).value;
      const merged = isObject(schema) ? this._merged(schema) : null;
      const property = this._resolve(own(own(merged, "properties"), "code")).value;
      if (isObject(property)) {
        add(property.const);
        if (!shared) list(property.enum).forEach(add);
      }
    }
    return found;
  }

  _exampleValues(holder) {
    if (isObject(holder.examples)) {
      return Object.values(holder.examples)
        .map((raw) => this._resolve(raw).value)
        .filter((example) => isObject(example) && Object.hasOwn(example, "value"))
        .map((example) => example.value);
    }
    return Object.hasOwn(holder, "example") ? [holder.example] : [];
  }

  _media(type, media, open, openExample) {
    const T = this._texts;
    const box = el("div", "nogat-api-media");
    const schema = this._resolve(media.schema).value;
    if (media.schema === undefined) {
      box.append(el("p", "nogat-api-sub", code(type)));
    } else {
      const kind = el("span", "nogat-api-type", this._type(media.schema, []));
      const line = el("summary", null, `${T.schema} `, code(type), " · ", kind);
      const details = el("details", "nogat-api-schema", line);
      details.open = open;
      if (isObject(schema)) {
        put(details, prose(schema.description), this._facets(schema, [], false));
      }
      put(details, this._nested(media.schema, []));
      const raw = el("details", "nogat-api-raw", el("summary", null, T.schemaJson));
      raw.addEventListener("toggle", () => {
        if (raw.open && raw.childElementCount === 1) raw.append(this._pre(schema ?? media.schema));
      });
      details.append(raw);
      box.append(details);
    }
    const examples = [];
    if (isObject(media.examples)) {
      for (const [key, raw] of Object.entries(media.examples)) {
        const example = this._resolve(raw).value;
        if (!isObject(example)) continue;
        examples.push({
          title: str(example.summary) || key,
          description: example.description,
          has: Object.hasOwn(example, "value"),
          value: example.value,
          external: web(example.externalValue, this._url),
        });
      }
    } else if (Object.hasOwn(media, "example")) {
      examples.push({ title: "", has: true, value: media.example });
    } else if (isObject(schema)) {
      for (const value of this._schemaExamples(schema)) {
        examples.push({ title: "", has: true, value });
      }
    }
    examples.forEach((example, index) => {
      const title = example.title ? `${T.example}: ${example.title}` : T.example;
      const details = el("details", "nogat-api-example", el("summary", null, title));
      details.open = openExample && index === 0;
      put(details, prose(example.description));
      if (example.has) {
        details.append(this._pre(example.value, type));
      } else if (example.external) {
        details.append(el("p", null, link(example.external, example.external)));
      }
      box.append(details);
    });
    return box;
  }

  _pre(value, type = "application/json") {
    const text =
      typeof value === "string" && !/json/i.test(type) ? value : JSON.stringify(value, null, 2);
    const pre = el("pre", "nogat-api-code", el("code", null, text ?? String(value)));
    pre.tabIndex = 0;
    return pre;
  }

  /** A schema's type in a few words: `string <date>`, `array<Point>`, `Station (object)`. */
  _type(schema, path) {
    const T = this._texts;
    if (schema === true || schema === undefined) return T.any;
    if (schema === false) return T.never;
    const { value, name, target, broken } = this._resolve(schema);
    if (broken) return `$ref ${broken}`;
    if (value === false) return T.never;
    if (!isObject(value)) return T.any;
    if (path.includes(target)) return fill(T.recursive, { name: name ?? T.schema });
    const kind = this._kind(value, [...path, target]);
    return name && name !== kind ? `${name} (${kind})` : kind;
  }

  _kind(schema, path) {
    const T = this._texts;
    const types = Array.isArray(schema.type) ? schema.type : str(schema.type) ? [schema.type] : [];
    const variants = list(schema.oneOf).length ? schema.oneOf : list(schema.anyOf);
    let parts;
    if (types.length) {
      parts = types.map((type) => (type === "array" ? this._array(schema, path) : String(type)));
    } else if (Object.hasOwn(schema, "const")) {
      parts = [jsonType(schema.const)];
    } else if (Array.isArray(schema.enum)) {
      parts = [...new Set(schema.enum.map(jsonType))];
    } else if (isObject(schema.properties) || schema.additionalProperties !== undefined) {
      parts = ["object"];
    } else if (schema.items !== undefined) {
      parts = [this._array(schema, path)];
    } else if (variants.length) {
      parts = [...new Set(variants.map((variant) => this._type(variant, path)))];
    } else if (list(schema.allOf).length) {
      parts = [schema.allOf.map((part) => this._type(part, path)).join(" & ")];
    } else if (list(schema.required).length) {
      parts = [fill(T.requires, { names: schema.required.map(shown).join(", ") })];
    } else {
      parts = [T.any];
    }
    let kind = parts.join(" | ");
    if (str(schema.format)) kind += ` <${schema.format}>`;
    if (schema.nullable === true) kind += " | null";
    return kind;
  }

  _array(schema, path) {
    return schema.items === undefined ? "array" : `array<${this._type(schema.items, path)}>`;
  }

  /** The schema with its `allOf` merged where every part is an object, else unchanged. */
  _merged(schema, seen = new Set()) {
    if (seen.has(schema)) return schema;
    seen.add(schema);
    const parts = list(schema.allOf).map((part) => this._resolve(part).value);
    if (!parts.length || !parts.every((part) => isObject(part) && this._objectLike(part))) {
      return schema;
    }
    const { allOf, ...rest } = schema;
    const properties = { ...(isObject(rest.properties) ? rest.properties : {}) };
    const required = [...list(rest.required)];
    let more = rest.additionalProperties;
    for (const part of parts) {
      const merged = this._merged(part, seen);
      Object.assign(properties, isObject(merged.properties) ? merged.properties : {});
      required.push(...list(merged.required));
      more ??= merged.additionalProperties;
    }
    const result = { type: "object", ...rest, properties, required: [...new Set(required)] };
    if (more !== undefined) result.additionalProperties = more;
    return result;
  }

  _objectLike(schema) {
    if (list(schema.oneOf).length || list(schema.anyOf).length) return false;
    const types = Array.isArray(schema.type) ? schema.type : [schema.type];
    return types.every((type) => type === undefined || type === "object" || type === "null");
  }

  /** What a schema holds below its own line: its fields or its items', and its variants. */
  _nested(schema, path) {
    const T = this._texts;
    const { value, target, broken } = this._resolve(schema);
    if (broken || !isObject(value) || path.includes(target) || path.length >= DEPTH_LIMIT) {
      return null;
    }
    const here = [...path, target];
    const merged = this._merged(value);
    const parts = [];
    const required = new Set(list(merged.required));
    const fields = entriesOf(merged.properties).map(([name, property]) => ({
      name,
      schema: property,
      required: required.has(name),
    }));
    if (isObject(merged.additionalProperties)) {
      fields.push({ name: T.otherFields, schema: merged.additionalProperties, other: true });
    }
    if (fields.length) parts.push(this._fields(fields, here));
    else if (isObject(merged.items) || typeof merged.items === "boolean") {
      parts.push(this._nested(merged.items, here));
    }
    for (const keyword of ["oneOf", "anyOf", "allOf"]) {
      const variants = list(merged[keyword]);
      if (variants.length) parts.push(this._variants(T[keyword], variants, here));
    }
    const shownParts = parts.filter(Boolean);
    if (shownParts.length < 2) return shownParts[0] ?? null;
    return el("div", null, ...shownParts);
  }

  _variants(title, variants, path) {
    const T = this._texts;
    const items = el("ol", "nogat-api-variants");
    variants.forEach((variant, index) => {
      const resolved = this._resolve(variant).value;
      const head = el(
        "div",
        "nogat-api-field-head",
        el("span", "nogat-api-variant", fill(T.variant, { n: index + 1 })),
        el("span", "nogat-api-type", this._type(variant, path)),
      );
      const item = el("li", null, head);
      if (isObject(resolved)) {
        const nested = this._nested(variant, path);
        put(item, prose(resolved.description), this._facets(resolved, []), nested);
      }
      items.append(item);
    });
    return el("div", "nogat-api-choice", el("p", "nogat-api-sub", title), items);
  }

  /** A list of named fields: parameters, headers, or the properties of an object. */
  _fields(fields, path) {
    const T = this._texts;
    const box = el("ul", "nogat-api-fields");
    for (const field of fields) {
      const resolved = this._resolve(field.schema).value;
      const schema = isObject(resolved) ? resolved : {};
      const name = field.other
        ? el("span", "nogat-api-other", field.name)
        : el("code", "nogat-api-name", field.name);
      const head = el(
        "div",
        "nogat-api-field-head",
        name,
        el("span", "nogat-api-type", this._type(field.schema, path)),
        field.place && el("span", "nogat-api-in", field.place),
        field.required ? el("span", "nogat-api-required", T.required) : null,
      );
      if (field.deprecated || schema.deprecated === true) {
        head.append(el("span", "nogat-api-flag nogat-api-deprecated", T.deprecated));
      }
      if (schema.readOnly === true) head.append(el("span", "nogat-api-flag", T.readOnly));
      if (schema.writeOnly === true) head.append(el("span", "nogat-api-flag", T.writeOnly));
      const description = str(field.description) || str(schema.description);
      const facets = this._facets(schema, field.examples ?? []);
      const nested = this._nested(field.schema, path);
      box.append(el("li", "nogat-api-field", head, prose(description), facets, nested));
    }
    return box;
  }

  /** The constraints of a schema, with the examples given beside it unless `examples` is off. */
  _facets(schema, given, examples = true) {
    const T = this._texts;
    const rows = [];
    const values = (name, items) => rows.push({ name, items, json: true });
    const words = (name, ...items) => rows.push({ name, items, json: false });
    if (Object.hasOwn(schema, "const")) values(T.constant, [schema.const]);
    if (Array.isArray(schema.enum)) values(T.allowed, schema.enum);
    if (Object.hasOwn(schema, "default")) values(T.default, [schema.default]);
    const bound = (exclusive, inclusive, open, closed) => {
      if (typeof exclusive === "number") return `${open} ${exclusive}`;
      if (typeof inclusive !== "number") return null;
      return `${exclusive === true ? open : closed} ${inclusive}`;
    };
    const low = bound(schema.exclusiveMinimum, schema.minimum, ">", "≥");
    const high = bound(schema.exclusiveMaximum, schema.maximum, "<", "≤");
    if (low || high) words(T.range, [low, high].filter(Boolean).join(", "));
    const between = (min, max) => {
      const hasMin = typeof min === "number";
      const hasMax = typeof max === "number";
      if (hasMin && min === max) return String(min);
      if (hasMin && hasMax) return `${min}–${max}`;
      if (hasMin) return `≥ ${min}`;
      return hasMax ? `≤ ${max}` : null;
    };
    const length = between(schema.minLength, schema.maxLength);
    if (length) words(T.length, length);
    const count = between(schema.minItems, schema.maxItems);
    if (count) words(T.items, count);
    if (schema.uniqueItems === true) words(T.unique);
    if (str(schema.pattern)) values(T.pattern, [schema.pattern]);
    if (typeof schema.multipleOf === "number") words(T.multipleOf, String(schema.multipleOf));
    if (examples) {
      const shownExamples = given.length ? given : this._schemaExamples(schema);
      if (shownExamples.length) values(T.example, shownExamples);
    }
    if (!rows.length) return null;
    const box = el("div", "nogat-api-facets");
    for (const { name, items, json } of rows) {
      const facet = el("span", "nogat-api-facet", label(items.length ? `${name}: ` : name));
      items.forEach((item, index) => {
        if (index) facet.append(", ");
        const text = json ? shown(item) : item;
        if (!json) {
          facet.append(text);
        } else if (text.length > INLINE_LIMIT && item !== null && typeof item === "object") {
          facet.classList.add("nogat-api-facet-block");
          facet.append(this._pre(item));
        } else {
          facet.append(code(text));
        }
      });
      box.append(facet);
    }
    return box;
  }

  _schemaExamples(schema) {
    if (Array.isArray(schema.examples)) return schema.examples;
    return Object.hasOwn(schema, "example") ? [schema.example] : [];
  }
}

if (!customElements.get("nogat-api-docs")) customElements.define("nogat-api-docs", NogatApiDocs);
