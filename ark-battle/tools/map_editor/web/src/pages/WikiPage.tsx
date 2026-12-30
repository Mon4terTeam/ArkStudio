import React, { useCallback, useEffect, useMemo, useState } from "react";
import { BookOpen, ChevronRight, FileText, Loader2, Search, X } from "lucide-react";
import {
  editorApi,
  type WikiCategoryGroup,
  type WikiDocResponse,
  type WikiSearchHit,
} from "../api/client";
import { usePlatformRouter } from "../shell/router";

/** Resolve a relative Markdown link against the current doc's POSIX path. */
function resolveRelativeDocPath(currentPath: string, href: string): string {
  const cleanHref = href.split("#")[0].trim();
  if (!cleanHref) return currentPath;
  const baseParts = currentPath.split("/").slice(0, -1);
  const segs = cleanHref.startsWith("/") ? cleanHref.slice(1).split("/") : [...baseParts, ...cleanHref.split("/")];
  const out: string[] = [];
  for (const s of segs) {
    if (!s || s === ".") continue;
    if (s === "..") out.pop();
    else out.push(s);
  }
  return out.join("/");
}

function renderInline(
  text: string,
  currentPath: string,
  onOpenDoc: (path: string) => void
): React.ReactNode[] {
  const nodes: React.ReactNode[] = [];
  // Match inline code, bold, italic, or links
  const pattern = /(`[^`]+`|\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\))/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let keyIdx = 0;
  while ((m = pattern.exec(text)) !== null) {
    if (m.index > last) {
      nodes.push(text.slice(last, m.index));
    }
    const tok = m[0];
    if (tok.startsWith("`")) {
      nodes.push(
        <code
          key={keyIdx++}
          className="px-1.5 py-0.5 rounded bg-[#182235] border border-[#263650] text-sky-200 font-mono text-[12px]"
        >
          {tok.slice(1, -1)}
        </code>
      );
    } else if (tok.startsWith("**")) {
      nodes.push(
        <strong key={keyIdx++} className="font-semibold text-slate-100">
          {tok.slice(2, -2)}
        </strong>
      );
    } else if (tok.startsWith("[")) {
      const splitIdx = tok.indexOf("](");
      const label = tok.slice(1, splitIdx);
      const href = tok.slice(splitIdx + 2, -1);
      if (/^https?:\/\//i.test(href)) {
        nodes.push(
          <a
            key={keyIdx++}
            href={href}
            target="_blank"
            rel="noreferrer"
            className="text-sky-400 hover:underline"
          >
            {label}
          </a>
        );
      } else if (href.includes(".md")) {
        const target = resolveRelativeDocPath(currentPath, href);
        nodes.push(
          <button
            key={keyIdx++}
            type="button"
            onClick={() => onOpenDoc(target)}
            className="text-sky-400 hover:text-sky-300 hover:underline cursor-pointer inline"
          >
            {label}
          </button>
        );
      } else {
        nodes.push(
          <span key={keyIdx++} className="text-sky-300">
            {label}
          </span>
        );
      }
    }
    last = m.index + tok.length;
  }
  if (last < text.length) {
    nodes.push(text.slice(last));
  }
  return nodes;
}

interface MarkdownViewProps {
  content: string;
  currentPath: string;
  onOpenDoc: (path: string) => void;
}

const MarkdownView: React.FC<MarkdownViewProps> = ({ content, currentPath, onOpenDoc }) => {
  const blocks = useMemo(() => {
    const lines = content.replace(/\r\n/g, "\n").split("\n");
    const out: React.ReactNode[] = [];
    let i = 0;
    let headingCounter = 0;

    // Strip YAML frontmatter if present
    if (lines[0]?.trim() === "---") {
      i = 1;
      while (i < lines.length && lines[i].trim() !== "---") i++;
      i++;
    }

    while (i < lines.length) {
      const line = lines[i];
      const trimmed = line.trim();

      if (!trimmed) {
        i++;
        continue;
      }

      // Skip raw HTML comment lines or vitepress meta tags cleanly
      if (trimmed.startsWith("<!--")) {
        while (i < lines.length && !lines[i].includes("-->")) i++;
        i++;
        continue;
      }

      // Fenced code block
      if (trimmed.startsWith("```")) {
        const lang = trimmed.slice(3).trim();
        const codeLines: string[] = [];
        i++;
        while (i < lines.length && !lines[i].trim().startsWith("```")) {
          codeLines.push(lines[i]);
          i++;
        }
        i++;
        out.push(
          <div key={`code-${i}`} className="my-3 rounded-lg bg-[#080c14] border border-[#1d2a40] overflow-hidden">
            {lang && (
              <div className="px-3 py-1 bg-[#101827] border-b border-[#1d2a40] text-[10px] font-mono text-slate-400">
                {lang}
              </div>
            )}
            <pre className="p-3 overflow-x-auto text-xs font-mono text-slate-200 leading-relaxed">
              <code>{codeLines.join("\n")}</code>
            </pre>
          </div>
        );
        continue;
      }

      // Heading
      const hm = trimmed.match(/^(#{1,4})\s+(.+)$/);
      if (hm) {
        const level = hm[1].length;
        const text = hm[2].trim();
        const cleanText = text.replace(/`([^`]+)`/g, "$1");
        const slug =
          cleanText
            .toLowerCase()
            .replace(/[^\w\u4e00-\u9fff-]+/g, "-")
            .replace(/^-|-$/g, "") || `h-${headingCounter}`;
        const hid = `${slug}-${headingCounter++}`;
        const cls =
          level === 1
            ? "text-xl font-bold text-slate-100 mt-2 mb-4 pb-2 border-b border-[#223047]"
            : level === 2
              ? "text-base font-semibold text-slate-100 mt-6 mb-2.5 pb-1 border-b border-[#1c283d]"
              : level === 3
                ? "text-sm font-semibold text-sky-200 mt-5 mb-2"
                : "text-xs font-semibold text-slate-200 mt-4 mb-1.5";
        out.push(
          <div key={hid} id={hid} className={cls}>
            {renderInline(text, currentPath, onOpenDoc)}
          </div>
        );
        i++;
        continue;
      }

      // Horizontal rule
      if (/^[-*_]{3,}$/.test(trimmed)) {
        out.push(<hr key={`hr-${i}`} className="my-5 border-[#1f2c42]" />);
        i++;
        continue;
      }

      // GFM Table
      if (trimmed.startsWith("|") && i + 1 < lines.length && /^\|?[\s:-]+\|/.test(lines[i + 1].trim())) {
        const parseRow = (r: string) =>
          r
            .trim()
            .replace(/^\|/, "")
            .replace(/\|$/, "")
            .split("|")
            .map((c) => c.trim());
        const headers = parseRow(line);
        i += 2;
        const rows: string[][] = [];
        while (i < lines.length && lines[i].trim().startsWith("|")) {
          rows.push(parseRow(lines[i]));
          i++;
        }
        out.push(
          <div key={`tbl-${i}`} className="my-3 overflow-x-auto rounded-lg border border-[#223047]">
            <table className="w-full text-xs text-left border-collapse">
              <thead className="bg-[#121b2c] text-slate-200">
                <tr>
                  {headers.map((h, hi) => (
                    <th key={hi} className="px-3 py-2 border-b border-[#223047] font-semibold">
                      {renderInline(h, currentPath, onOpenDoc)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-[#1a2538]">
                {rows.map((r, ri) => (
                  <tr key={ri} className="hover:bg-[#101827]">
                    {r.map((cell, ci) => (
                      <td key={ci} className="px-3 py-1.5 text-slate-300 align-top">
                        {renderInline(cell, currentPath, onOpenDoc)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
        continue;
      }

      // Blockquote
      if (trimmed.startsWith(">")) {
        const qLines: string[] = [];
        while (i < lines.length && lines[i].trim().startsWith(">")) {
          qLines.push(lines[i].trim().replace(/^>\s?/, ""));
          i++;
        }
        out.push(
          <blockquote
            key={`bq-${i}`}
            className="my-3 pl-3.5 py-1.5 border-l-2 border-sky-500/60 bg-sky-950/15 text-xs text-slate-300 space-y-1"
          >
            {qLines.map((ql, qi) => (
              <p key={qi}>{renderInline(ql, currentPath, onOpenDoc)}</p>
            ))}
          </blockquote>
        );
        continue;
      }

      // Unordered / Ordered list
      if (/^[-*+]\s+/.test(trimmed) || /^\d+\.\s+/.test(trimmed)) {
        const isOrdered = /^\d+\.\s+/.test(trimmed);
        const items: string[] = [];
        while (
          i < lines.length &&
          (/^[-*+]\s+/.test(lines[i].trim()) || /^\d+\.\s+/.test(lines[i].trim()))
        ) {
          items.push(lines[i].trim().replace(/^([-*+]|\d+\.)\s+/, ""));
          i++;
        }
        const Tag = isOrdered ? "ol" : "ul";
        out.push(
          <Tag
            key={`list-${i}`}
            className={`my-2.5 space-y-1.5 pl-5 text-[13px] text-slate-300 leading-relaxed ${
              isOrdered ? "list-decimal" : "list-disc"
            }`}
          >
            {items.map((it, ii) => (
              <li key={ii}>{renderInline(it, currentPath, onOpenDoc)}</li>
            ))}
          </Tag>
        );
        continue;
      }

      // Markdown image line
      const imgMatch = trimmed.match(/^!\[([^\]]*)\]\(([^)]+)\)$/);
      if (imgMatch) {
        const alt = imgMatch[1];
        const rawSrc = imgMatch[2];
        const src = /^https?:\/\//i.test(rawSrc)
          ? rawSrc
          : `/api/wiki/asset/${resolveRelativeDocPath(currentPath, rawSrc)}`;
        out.push(
          <figure key={`img-${i}`} className="my-4">
            <img
              src={src}
              alt={alt}
              className="max-w-full rounded-lg border border-[#223047] bg-[#0a0f18]"
            />
            {alt && <figcaption className="text-[11px] text-slate-500 mt-1">{alt}</figcaption>}
          </figure>
        );
        i++;
        continue;
      }

      // Simple paragraph (strip inline HTML tags like <p class="...">)
      const pLines: string[] = [];
      while (
        i < lines.length &&
        lines[i].trim() &&
        !lines[i].trim().startsWith("#") &&
        !lines[i].trim().startsWith("```") &&
        !lines[i].trim().startsWith(">") &&
        !lines[i].trim().startsWith("|") &&
        !/^[-*+]\s+/.test(lines[i].trim()) &&
        !/^\d+\.\s+/.test(lines[i].trim())
      ) {
        pLines.push(lines[i].trim().replace(/<\/?p[^>]*>/gi, ""));
        i++;
      }
      const pText = pLines.join(" ").trim();
      if (pText) {
        out.push(
          <p key={`p-${i}`} className="my-2.5 text-[13px] text-slate-300 leading-7">
            {renderInline(pText, currentPath, onOpenDoc)}
          </p>
        );
      }
    }
    return out;
  }, [content, currentPath, onOpenDoc]);

  return <div>{blocks}</div>;
};

export const WikiPage: React.FC = () => {
  const sub = usePlatformRouter((s) => s.sub);
  const navigate = usePlatformRouter((s) => s.navigate);

  const [categories, setCategories] = useState<WikiCategoryGroup[]>([]);
  const [totalDocs, setTotalDocs] = useState(0);
  const [treeLoading, setTreeLoading] = useState(true);
  const [treeError, setTreeError] = useState<string | null>(null);

  const activePath = sub || "index.md";
  const [doc, setDoc] = useState<WikiDocResponse | null>(null);
  const [docLoading, setDocLoading] = useState(false);
  const [docError, setDocError] = useState<string | null>(null);

  const [searchQuery, setSearchQuery] = useState("");
  const [searchHits, setSearchHits] = useState<WikiSearchHit[] | null>(null);
  const [searching, setSearching] = useState(false);

  const openDoc = useCallback(
    (path: string) => {
      setSearchHits(null);
      navigate("wiki", path);
    },
    [navigate]
  );

  useEffect(() => {
    let cancelled = false;
    setTreeLoading(true);
    void editorApi
      .fetchWikiTree()
      .then((res) => {
        if (cancelled) return;
        setCategories(res.categories || []);
        setTotalDocs(res.total || 0);
        setTreeError(null);
      })
      .catch((e) => {
        if (!cancelled) setTreeError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        if (!cancelled) setTreeLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    setDocLoading(true);
    setDocError(null);
    void editorApi
      .fetchWikiDoc(activePath)
      .then((res) => {
        if (!cancelled) setDoc(res);
      })
      .catch((e) => {
        if (!cancelled) setDocError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        if (!cancelled) setDocLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activePath]);

  const runSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = searchQuery.trim();
    if (!q) {
      setSearchHits(null);
      return;
    }
    setSearching(true);
    try {
      const res = await editorApi.searchWiki(q);
      setSearchHits(res.results || []);
    } catch {
      setSearchHits([]);
    } finally {
      setSearching(false);
    }
  };

  return (
    <div className="flex-1 flex min-h-0 overflow-hidden bg-[#0b0f18] text-slate-200 select-text">
      {/* Left Sidebar: Search + Categorized Tree */}
      <aside className="w-64 xl:w-72 shrink-0 border-r border-[#1f2c40] bg-[#0d1320] flex flex-col min-h-0">
        <div className="p-3 border-b border-[#1d283b] space-y-2">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-200">
            <span className="flex items-center gap-1.5">
              <BookOpen className="w-3.5 h-3.5 text-purple-400" />
              <span>机制 Wiki</span>
            </span>
            <span className="text-[11px] text-slate-500 font-normal">{totalDocs} 篇</span>
          </div>
          <form onSubmit={(e) => void runSearch(e)} className="relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2" />
            <input
              value={searchQuery}
              onChange={(e) => {
                setSearchQuery(e.target.value);
                if (!e.target.value.trim()) setSearchHits(null);
              }}
              placeholder="搜索文档…"
              className="w-full h-7 pl-8 pr-7 rounded bg-[#090d16] border border-[#24324a] focus:border-sky-500/60 outline-none text-xs text-slate-100"
            />
            {searchQuery && (
              <button
                type="button"
                onClick={() => {
                  setSearchQuery("");
                  setSearchHits(null);
                }}
                className="absolute right-2 top-1.5 text-slate-400 hover:text-slate-200 cursor-pointer"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </form>
        </div>

        <div className="flex-1 overflow-y-auto p-2.5 space-y-3">
          {treeLoading ? (
            <div className="flex items-center gap-2 text-xs text-slate-400 p-2">
              <Loader2 className="w-3.5 h-3.5 animate-spin text-purple-400" />
              <span>载入文档目录…</span>
            </div>
          ) : treeError ? (
            <div className="text-xs text-rose-300 p-2">{treeError}</div>
          ) : searchHits !== null ? (
            <div className="space-y-1.5">
              <div className="text-[11px] text-slate-400 px-1 flex items-center justify-between">
                <span>搜索结果 ({searchHits.length})</span>
                {searching && <Loader2 className="w-3 h-3 animate-spin" />}
              </div>
              {searchHits.length === 0 ? (
                <div className="text-xs text-slate-500 p-2">未找到匹配内容</div>
              ) : (
                searchHits.map((hit) => (
                  <button
                    key={hit.path}
                    type="button"
                    onClick={() => openDoc(hit.path)}
                    className="w-full text-left p-2 rounded-md bg-[#111929] hover:bg-[#18243a] border border-[#202d44] cursor-pointer space-y-0.5"
                  >
                    <div className="text-xs font-medium text-sky-200 truncate">{hit.title}</div>
                    <div className="text-[10px] text-slate-500">{hit.category_label}</div>
                    <div className="text-[11px] text-slate-400 line-clamp-2">{hit.snippet}</div>
                  </button>
                ))
              )}
            </div>
          ) : (
            categories.map((cat) => (
              <div key={cat.key} className="space-y-1">
                <div className="px-2 text-[11px] font-semibold text-slate-400 tracking-wide">
                  {cat.label}
                </div>
                <div className="space-y-0.5">
                  {cat.docs.map((item) => {
                    const active = activePath === item.path;
                    return (
                      <button
                        key={item.path}
                        type="button"
                        onClick={() => openDoc(item.path)}
                        className={`w-full text-left px-2 py-1.5 rounded-md text-xs flex items-center gap-1.5 cursor-pointer transition-colors ${
                          active
                            ? "bg-sky-500/15 text-sky-200 border border-sky-500/35 font-medium"
                            : "text-slate-300 hover:bg-[#141d2e] hover:text-slate-100"
                        }`}
                      >
                        <FileText className="w-3 h-3 shrink-0 text-slate-500" />
                        <span className="truncate">{item.title}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
            ))
          )}
        </div>
      </aside>

      {/* Center: Markdown Document Reader */}
      <main className="flex-1 overflow-y-auto px-8 py-6">
        <div className="max-w-3xl mx-auto">
          {docLoading ? (
            <div className="flex items-center gap-2 text-xs text-slate-400 py-10">
              <Loader2 className="w-4 h-4 animate-spin text-sky-400" />
              <span>正在载入文档…</span>
            </div>
          ) : docError ? (
            <div className="p-4 rounded-lg bg-rose-950/40 border border-rose-500/40 text-xs text-rose-200">
              {docError}
            </div>
          ) : doc ? (
            <>
              <div className="flex items-center gap-1.5 text-[11px] text-slate-500 mb-3 font-mono">
                <span>docs/mechanics</span>
                <ChevronRight className="w-3 h-3" />
                <span className="text-slate-400">{doc.category_label}</span>
                <ChevronRight className="w-3 h-3" />
                <span className="text-sky-300">{doc.path}</span>
              </div>
              <MarkdownView content={doc.content} currentPath={doc.path} onOpenDoc={openDoc} />
            </>
          ) : null}
        </div>
      </main>

      {/* Right TOC */}
      {doc && doc.headings.length > 1 && (
        <aside className="hidden xl:block w-56 shrink-0 border-l border-[#1f2c40] bg-[#0d1320]/60 overflow-y-auto p-4">
          <div className="text-[11px] font-semibold text-slate-400 mb-2">本页目录</div>
          <div className="space-y-1">
            {doc.headings.slice(0, 60).map((h) => (
              <button
                key={h.id}
                type="button"
                onClick={() => {
                  const el = document.getElementById(h.id);
                  el?.scrollIntoView({ behavior: "smooth", block: "start" });
                }}
                style={{ paddingLeft: `${Math.max(0, h.level - 1) * 10}px` }}
                className="block w-full text-left text-[11px] text-slate-400 hover:text-sky-300 truncate py-0.5 cursor-pointer"
              >
                {h.text}
              </button>
            ))}
          </div>
        </aside>
      )}
    </div>
  );
};
