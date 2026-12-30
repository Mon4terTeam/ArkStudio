import { Trash2, X } from "lucide-react";
import { removeSelected, select } from "./store";

export function Head({ title, sub, removable }: { title: string; sub?: string; removable?: boolean }) {
  return (
    <header className="head">
      <div>
        <h2>{title}</h2>
        {sub && <p>{sub}</p>}
      </div>
      {removable && (
        <button type="button" className="btn icon ghost" aria-label="删除" title="删除（Delete）" onClick={removeSelected}><Trash2 size={16} /></button>
      )}
      <button type="button" className="btn icon ghost" aria-label="取消选中" title="取消选中（Esc）" onClick={() => select(null)}><X size={16} /></button>
    </header>
  );
}
