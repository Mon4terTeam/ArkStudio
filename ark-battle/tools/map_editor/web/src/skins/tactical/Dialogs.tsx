import { X } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { PreviewViewport } from "../../components/RightInspector";
import { formatThemeDisplayName } from "../../engine/labels";
import { useCatalogStore } from "../../store/catalogStore";
import { useSessionStore } from "../../store/sessionStore";
import { NAME_HINT, guard, open, save, setTheme, toast, useParts, useStore, validName } from "./store";
import { MapThumb } from "./MapThumb";
import { Num, SearchBox, matches } from "./ui";

function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (!ref.current?.open) ref.current?.showModal();
  }, []);
  return (
    <dialog ref={ref} className={wide ? "wide" : undefined} onClose={onClose} onClick={(event) => event.target === ref.current && onClose()} aria-label={title}>
      <header>
        <h2>{title}</h2>
        <button type="button" className="btn icon ghost" aria-label="关闭" onClick={onClose}>
          <X size={17} />
        </button>
      </header>
      {children}
    </dialog>
  );
}

function NewDialog({ close }: { close: () => void }) {
  const themes = useCatalogStore((state) => state.themes);
  const [name, setName] = useState("new_map");
  const [width, setWidth] = useState(12);
  const [height, setHeight] = useState(8);
  const [theme, setTheme] = useState(useStore.getState().project.theme_id);
  return (
    <Modal title="新建地图" onClose={close}>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          close();
          guard(() => void useSessionStore.getState().createNewProject({ name: name.trim(), width, height, theme_id: theme }));
        }}
      >
        <label className="field">
          <span>名称</span>
          <input autoFocus value={name} onChange={(event) => setName(event.target.value)} />
          {!validName(name.trim()) && <small className="tone-error">{NAME_HINT}</small>}
        </label>
        <label className="field">
          <span>场景主题</span>
          <select value={theme} onChange={(event) => setTheme(event.target.value)}>
            {!themes.some((item) => item.canonical_id === theme) && <option value={theme}>{theme}</option>}
            {themes.map((item) => <option key={item.canonical_id} value={item.canonical_id}>{formatThemeDisplayName(item)}</option>)}
          </select>
        </label>
        <div className="grid2">
          <Num label="宽（列）" value={width} min={6} max={64} onChange={(value) => setWidth(Math.round(value))} />
          <Num label="高（行）" value={height} min={5} max={48} onChange={(value) => setHeight(Math.round(value))} />
        </div>
        <footer>
          <button type="button" className="btn" onClick={close}>取消</button>
          <button type="submit" className="btn primary" disabled={!validName(name.trim())}>新建</button>
        </footer>
      </form>
    </Modal>
  );
}

function OpenDialog({ close }: { close: () => void }) {
  const { savedProjects, templates, themes, refreshProjectList } = useCatalogStore();
  useEffect(() => {
    refreshProjectList().catch(() => toast("地图列表没有刷新成功，显示的是上次的结果"));
  }, []);
  const themeName = (id: string) => {
    const theme = themes.find((item) => item.canonical_id === id);
    return theme ? formatThemeDisplayName(theme) : id;
  };
  const card = (id: string, name: string, note: string, saved: boolean) => (
    <button
      key={id} type="button"
      onClick={() => {
        close();
        guard(() => void open(id, saved));
      }}
    >
      <MapThumb id={id} />
      <b>{name}</b>
      <small>{note}</small>
    </button>
  );
  return (
    <Modal title="打开地图" onClose={close} wide>
      <div className="library-sheet">
        <h3>我的地图</h3>
        {savedProjects.length ? (
          <div className="maps">{savedProjects.map((item) => card(item.name, item.name, `${item.width}×${item.height}，${themeName(item.theme_id)}`, true))}</div>
        ) : (
          <p className="empty">还没有保存过地图。</p>
        )}
        <h3>开局模板</h3>
        <div className="maps">{templates.map((item) => card(item.id, item.name, themeName(item.theme_id), false))}</div>
      </div>
    </Modal>
  );
}

function ThemeDialog({ close, current }: { close: () => void; current: string }) {
  const themes = useCatalogStore((state) => state.themes);
  const [query, setQuery] = useState("");
  const found = themes.filter((item) => matches(query, formatThemeDisplayName(item), item.official_code, item.summary));
  return (
    <Modal title="换场景主题" onClose={close} wide>
      <div className="library-sheet">
        <SearchBox value={query} onChange={setQuery} label="搜索活动或关卡名" autoFocus />
        <div className="themes">
          {found.map((item) => (
            <button key={item.canonical_id} type="button" title={item.summary} aria-pressed={item.canonical_id === current} onClick={() => { close(); if (item.canonical_id !== current) setTheme(item.canonical_id); }}>
              <img src={item.thumbnail_url} alt="" loading="lazy" />
              {formatThemeDisplayName(item)}
            </button>
          ))}
        </div>
        {!found.length && <p className="empty">没有符合的主题。</p>}
      </div>
    </Modal>
  );
}

/** 预览画面沿用经典版的组件，挂在皮肤外面，两边的样式互不影响。 */
function PreviewDialog({ close }: { close: () => void }) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && close();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return createPortal(
    <div className="tac-preview" onClick={(event) => event.target === event.currentTarget && close()}>
      <PreviewViewport full />
      <button type="button" className="tac-preview-close" onClick={close}>关闭（Esc）</button>
    </div>,
    document.body,
  );
}

const KEYS: [string, string][] = [
  ["1 – 4", "切换场景、机制、敌人、词条"],
  ["V", "选择"],
  ["B / N / M / P", "场景层：地形、花纹、贴面、摆件"],
  ["W / L / E", "场景层：水面、光源、擦除"],
  ["F / G / Q", "机制层：功能格、装置、选区"],
  ["R / C / E", "机制层：阶段规则、镜头和视野、擦除"],
  ["R", "敌人层：画路线，选中出怪动作时会自动绑定"],
  ["D", "词条层：涂禁部署格"],
  ["T", "显示地块属性"],
  ["0", "适应画布"],
  ["空格", "播放或暂停推演"],
  ["Delete", "删除选中物体"],
  ["⌘Z / ⇧⌘Z", "撤销、重做"],
];

export function Dialogs() {
  const { dialog, pending, project } = useParts("dialog", "pending", "project");
  const close = () => useStore.setState({ dialog: null });
  const drop = () => useStore.setState({ pending: null });
  const proceed = () => {
    const next = useStore.getState().pending;
    drop();
    next?.();
  };
  if (dialog === "overwrite") {
    return (
      <Modal key="overwrite" title={`覆盖已有的“${project.name}”？`} onClose={close}>
        <p>已经有一张同名地图，覆盖后原来那张找不回来。想另存一份，先取消，再到左上角菜单改名称。</p>
        <footer>
          <button type="button" className="btn" onClick={close}>取消</button>
          <button
            type="button" className="btn danger"
            onClick={async () => {
              close();
              if (await save(true)) proceed();
            }}
          >
            覆盖
          </button>
        </footer>
      </Modal>
    );
  }
  if (pending) {
    return (
      <Modal key="pending" title={`保存对“${project.name}”的修改？`} onClose={drop}>
        <p>不保存的话，这次的修改会丢失，也无法撤销。</p>
        <footer>
          <button type="button" className="btn danger" onClick={proceed}>
            不保存
          </button>
          <span className="spacer" />
          <button type="button" className="btn" onClick={drop}>
            取消
          </button>
          <button
            type="button"
            className="btn primary"
            onClick={async () => {
              if (await save()) proceed();
            }}
          >
            保存并继续
          </button>
        </footer>
      </Modal>
    );
  }
  if (dialog === "new") return <NewDialog close={close} />;
  if (dialog === "open") return <OpenDialog close={close} />;
  if (dialog === "theme") return <ThemeDialog close={close} current={project.theme_id} />;
  if (dialog === "preview") return <PreviewDialog close={close} />;
  if (dialog === "keys") {
    return (
      <Modal title="快捷键" onClose={close}>
        <dl className="keys">
          {KEYS.map(([key, text]) => (
            <div key={key}>
              <dt>{key}</dt>
              <dd>{text}</dd>
            </div>
          ))}
        </dl>
      </Modal>
    );
  }
  return null;
}
