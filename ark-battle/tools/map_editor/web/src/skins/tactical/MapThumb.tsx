import { useEffect, useRef, useState } from "react";
import { editorApi } from "../../api/client";
import { subscribeImageLoads } from "../../engine/imageCache";
import { useCatalogStore } from "../../store/catalogStore";
import { drawArt, drawGates } from "./draw";
import { viewOf, type Project } from "./model";

/** 滚到可见处才读取工程，用和画布相同的方式画出整张地图。 */
export function MapThumb({ id }: { id: string }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [project, setProject] = useState<Project | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let live = true;
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return;
      observer.disconnect();
      editorApi.loadProject(id).then(
        async (source) => {
          await useCatalogStore.getState().ensureThemeDetail(source.theme_id).catch(() => null);
          if (live) setProject(viewOf(source));
        },
        () => live && setFailed(true),
      );
    });
    observer.observe(canvas.current!);
    return () => {
      live = false;
      observer.disconnect();
    };
  }, [id]);

  useEffect(() => {
    if (!project) return;
    let frame = 0;
    const paint = () => {
      frame = 0;
      const element = canvas.current;
      const ctx = element?.getContext("2d");
      if (!element || !ctx) return;
      const { clientWidth: width, clientHeight: height } = element;
      element.width = Math.round(width * devicePixelRatio);
      element.height = Math.round(height * devicePixelRatio);
      ctx.scale(devicePixelRatio, devicePixelRatio);
      const ts = Math.min((width - 16) / project.width, (height - 16) / project.height);
      const view = { ts, ox: (width - ts * project.width) / 2, oy: (height - ts * project.height) / 2 };
      drawArt(ctx, project, view);
      drawGates(ctx, project, view);
    };
    const request = () => {
      frame ||= requestAnimationFrame(paint);
    };
    request();
    const unsubscribe = subscribeImageLoads(request);
    return () => {
      unsubscribe();
      cancelAnimationFrame(frame);
    };
  }, [project]);

  return (
    <span className="thumb">
      <canvas ref={canvas} aria-hidden="true" />
      {failed && <span>预览没读到</span>}
    </span>
  );
}
