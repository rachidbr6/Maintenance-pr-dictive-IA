// Mise en forme des nombres et des dates (francais).

const numberFormats = new Map();

export function num(value, digits = 1) {
  if (value === null || value === undefined || !Number.isFinite(value)) return "–";
  let f = numberFormats.get(digits);
  if (!f) {
    f = new Intl.NumberFormat("fr-FR", { minimumFractionDigits: digits, maximumFractionDigits: digits });
    numberFormats.set(digits, f);
  }
  return f.format(value);
}

export function pct(value, digits = 0) {
  if (value === null || value === undefined || !Number.isFinite(value)) return "–";
  return `${num(value * 100, digits)} %`;
}

const SUP = { "-": "⁻", 0: "⁰", 1: "¹", 2: "²", 3: "³", 4: "⁴", 5: "⁵", 6: "⁶", 7: "⁷", 8: "⁸", 9: "⁹" };
export const superscript = (n) => String(n).split("").map((c) => SUP[c] ?? c).join("");

/** Exposant commun pour un axe : 2,4e-5 -> { e: -5, m: 2.4 } */
export function exponentOf(max) {
  if (!(max > 0)) return 0;
  return Math.floor(Math.log10(max));
}

export function sci(value, digits = 1) {
  if (value === null || value === undefined || !Number.isFinite(value)) return "–";
  if (value === 0) return "0";
  const e = exponentOf(Math.abs(value));
  return `${num(value / 10 ** e, digits)} × 10${superscript(e)}`;
}

export function hz(value) {
  if (value === null || value === undefined || !Number.isFinite(value)) return "–";
  return `${num(value, value < 100 ? 1 : 0)} Hz`;
}

export function db(value, digits = 1) {
  if (value === null || value === undefined || !Number.isFinite(value)) return "–";
  return `${num(value, digits)} dB`;
}

/** Duree en heures -> "45 min", "6,5 h", "27 j" */
export function duration(hours) {
  if (hours === null || hours === undefined || !Number.isFinite(hours)) return "–";
  if (hours < 1) return `${Math.round(hours * 60)} min`;
  if (hours < 72) return `${num(hours, hours < 10 ? 1 : 0)} h`;
  const days = hours / 24;
  return `${num(days, days < 10 ? 1 : 0)} j`;
}

// Les horodatages IMS sont "naifs" (heure locale du banc) : on les lit et les affiche tels quels.
export const parseTime = (iso) => new Date(iso);

const dateTimeFmt = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const fullFmt = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit" });
const dayFmt = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "short" });
const yearFmt = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "short", year: "numeric" });

export const dateTime = (iso) => (iso ? dateTimeFmt.format(parseTime(iso)) : "–");
export const fullDateTime = (iso) => (iso ? fullFmt.format(parseTime(iso)) : "–");
export const day = (date) => dayFmt.format(date);
export const dayYear = (iso) => (iso ? yearFmt.format(parseTime(iso)) : "–");

export function escapeHtml(text) {
  return String(text ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

/** Markdown minimal des rapports : titres, listes, tableaux, gras, italique. */
export function markdown(src) {
  const inline = (s) =>
    escapeHtml(s)
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[\s(])_(.+?)_(?=[\s).,;:]|$)/g, "$1<em>$2</em>")
      .replace(/`([^`]+)`/g, "<code>$1</code>");
  const lines = String(src || "").split(/\r?\n/);
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i += 1; continue; }
    const h = line.match(/^(#{1,3})\s+(.*)$/);
    if (h) { out.push(`<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`); i += 1; continue; }
    if (line.startsWith("|")) {
      const rows = [];
      while (i < lines.length && lines[i].startsWith("|")) { rows.push(lines[i]); i += 1; }
      const cells = (r) => r.replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      const body = rows.filter((r) => !/^\|[\s|:-]+\|$/.test(r));
      const [head, ...rest] = body;
      out.push("<table><thead><tr>" + cells(head).map((c) => `<th>${inline(c)}</th>`).join("") + "</tr></thead><tbody>"
        + rest.map((r) => "<tr>" + cells(r).map((c) => `<td>${inline(c)}</td>`).join("") + "</tr>").join("")
        + "</tbody></table>");
      continue;
    }
    if (/^[-*]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^[-*]\s+/.test(lines[i])) { items.push(lines[i].replace(/^[-*]\s+/, "")); i += 1; }
      out.push("<ul>" + items.map((it) => `<li>${inline(it)}</li>`).join("") + "</ul>");
      continue;
    }
    const para = [];
    while (i < lines.length && lines[i].trim() && !/^(#{1,3}\s|\||[-*]\s)/.test(lines[i])) { para.push(lines[i]); i += 1; }
    out.push(`<p>${inline(para.join(" "))}</p>`);
  }
  return out.join("\n");
}
