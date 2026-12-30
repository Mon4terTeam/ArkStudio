import { Check, ChevronDown, CircleAlert, Download, FilePlus2, FolderOpen, Layers2, Moon, Redo2, Repeat2, Save, Sun, Swords, TriangleAlert, Undo2, Upload } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useProjectStore } from "../../store/projectStore";
import { useCatalogStore } from "../../store/catalogStore";
import { useSessionStore } from "../../store/sessionStore";
import { useWorkspaceStore } from "../../store/workspaceStore";
import { contractsOf } from "./contracts";
import type { Layer } from "./model";
import { findIssues, type Issue } from "./sim";
import { NAME_HINT, edit, focusCell, guard, redo, save, select, setLayer, setScope, run as record, toClassic, undo, useParts, useStore, validName } from "./store";

export const LAYERS: { id: Layer; name: string; hint: string }[] = [
  { id: "scene", name: "场景", hint: "地形、花纹、贴面、摆件、水面、光源" },
  { id: "mech", name: "机制", hint: "功能格、装置、选区、阶段规则、镜头和视野" },
  { id: "enemy", name: "敌人", hint: "出怪编排与路线" },
  { id: "affix", name: "词条", hint: "危机合约、关卡词条与禁部署格" },
];

function useDismiss(open: boolean, close: () => void) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (event: PointerEvent) => !ref.current?.contains(event.target as Node) && close();
    const escape = (event: KeyboardEvent) => event.key === "Escape" && close();
    window.addEventListener("pointerdown", away);
    window.addEventListener("keydown", escape);
    return () => {
      window.removeEventListener("pointerdown", away);
      window.removeEventListener("keydown", escape);
    };
  }, [open]);
  return ref;
}

export function TopBar() {
  const { project, layer, dirty, canUndo, canRedo, dark } = useParts("project", "layer", "dirty", "canUndo", "canRedo", "dark");
  const errorsFound = useSessionStore((state) => state.validationErrors);
  const warnings = useSessionStore((state) => state.warnings);
  const stored = useCatalogStore((state) => state.savedProjects.some((item) => item.name === project.name));
  const [menu, setMenu] = useState(false);
  const [checks, setChecks] = useState(false);
  const menuRef = useDismiss(menu, () => setMenu(false));
  const checksRef = useDismiss(checks, () => setChecks(false));
  const issues = useMemo((): Issue[] => [
    ...findIssues(project),
    ...contractsOf(project).required.filter((fork) => fork.missing).map((fork): Issue => ({ tone: "error", affix: fork.items[0].id, text: `必选合约还没选：${fork.title}` })),
    ...[...new Set(errorsFound)].map((text): Issue => ({ tone: "error", text })),
    ...[...new Set(warnings)].map((text): Issue => ({ tone: "warn", text })),
  ], [project, errorsFound, warnings]);
  const errors = issues.filter((issue) => issue.tone === "error").length;
  const run = (action: () => void) => () => {
    setMenu(false);
    action();
  };

  return (
    <header className="topbar">
      <div className="pop-anchor" ref={menuRef}>
        <button type="button" className="file" aria-expanded={menu} aria-haspopup="menu" onClick={() => setMenu(!menu)}>
          <b>{project.name}</b>
          <span className={dirty || !stored ? "state unsaved" : "state"}>{dirty ? "未保存" : stored ? "已保存" : "尚未保存"}</span>
          <ChevronDown size={15} />
        </button>
        {menu && (
          <div className="menu" role="menu">
            <label className="menu-name">
              <span>地图名称</span>
              <input value={project.name} onChange={(event) => edit((draft) => { draft.name = event.target.value; }, "name")} />
              {!validName(project.name.trim()) && <small className="tone-error">{NAME_HINT}</small>}
            </label>
            <button type="button" role="menuitem" onClick={run(() => void save())}>
              <Save size={15} /> 保存 <kbd>⌘S</kbd>
            </button>
            <button type="button" role="menuitem" onClick={run(() => useStore.setState({ dialog: "new" }))}>
              <FilePlus2 size={15} /> 新建地图
            </button>
            <button type="button" role="menuitem" onClick={run(() => useStore.setState({ dialog: "open" }))}>
              <FolderOpen size={15} /> 打开地图 <kbd>⌘O</kbd>
            </button>
            <button type="button" role="menuitem" onClick={run(() => guard(() => useWorkspaceStore.getState().setModal("import")))}>
              <Upload size={15} /> 导入官方关卡
            </button>
            <button type="button" role="menuitem" onClick={run(() => void useSessionStore.getState().exportCurrentBundle())}>
              <Download size={15} /> 导出地图包
            </button>
            {project.scene_name && (
              <button type="button" role="menuitem" title="官方原场景直接用原关的模型；自定义场景按这里的贴面和摆件搭建" onClick={run(() => record(() => useProjectStore.getState().setSceneMode(project.scene_mode === "native" ? "custom" : "native")))}>
                <Layers2 size={15} /> {project.scene_mode === "native" ? "改用自定义场景" : "改用官方原场景"}
              </button>
            )}
            <button type="button" role="menuitem" onClick={run(() => useStore.setState({ dark: !dark }))}>
              {dark ? <Sun size={15} /> : <Moon size={15} />} {dark ? "浅色界面" : "深色界面"}
            </button>
            <button type="button" role="menuitem" onClick={run(() => toClassic())}>
              <Repeat2 size={15} /> 切回经典版
            </button>
          </div>
        )}
      </div>

        <nav className="layers" aria-label="编辑层">
          {LAYERS.map((item, index) => (
            <button key={item.id} type="button" aria-current={item.id === layer ? "page" : undefined} title={`${item.hint}（${index + 1}）`} onClick={() => setLayer(item.id)}>
              {item.name}
            </button>
          ))}
        </nav>

      <div className="bar-right">
            <button type="button" className="bar-icon" aria-label="撤销" title="撤销（⌘Z）" disabled={!canUndo} onClick={undo}>
              <Undo2 size={17} />
            </button>
            <button type="button" className="bar-icon" aria-label="重做" title="重做（⇧⌘Z）" disabled={!canRedo} onClick={redo}>
              <Redo2 size={17} />
            </button>
            <div className="pop-anchor" ref={checksRef}>
              <button type="button" className="bar-text" aria-expanded={checks} onClick={() => setChecks(!checks)}>
                {errors ? <CircleAlert size={16} className="tone-error" /> : issues.length ? <TriangleAlert size={16} className="tone-warn" /> : <Check size={16} />}
                {issues.length ? `${issues.length} 处待查` : "检查通过"}
              </button>
              {checks && (
                <div className="menu checks">
                  {issues.length ? (
                    issues.map((issue) => (
                      <button
                        key={issue.text}
                        type="button"
                        onClick={() => {
                          setChecks(false);
                          if (issue.ref) {
                            setLayer("enemy");
                            setScope(issue.ref.scope);
                            select({ kind: "action", ref: issue.ref });
                          } else if (issue.affix) {
                            setLayer("affix");
                            select({ kind: "affix", id: issue.affix });
                          } else if (issue.cell) {
                            select({ kind: "tile", row: issue.cell[0], col: issue.cell[1] });
                          }
                          if (issue.cell) focusCell(issue.cell);
                        }}
                      >
                        {issue.tone === "error" ? <CircleAlert size={15} className="tone-error" /> : <TriangleAlert size={15} className="tone-warn" />}
                        {issue.text}
                      </button>
                    ))
                  ) : (
                    <p>没有发现会影响出战的问题。</p>
                  )}
                </div>
              )}
            </div>
        <button type="button" className="go" onClick={() => { useStore.setState({ playing: false }); useWorkspaceStore.getState().setEditorMode("play"); }}>
          <Swords size={16} /> 出战整备
        </button>
      </div>
    </header>
  );
}

