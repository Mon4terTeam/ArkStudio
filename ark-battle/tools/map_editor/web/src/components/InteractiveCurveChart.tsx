import React, { useEffect, useId, useMemo, useRef, useState } from "react";

export interface CurvePoint {
  key: string;
  label: string;
  value: number;
  defaultValue: number;
  badge?: string;
  subInfo?: string;
}

export interface InteractiveCurveChartProps {
  points: CurvePoint[];
  accentColor: string;
  min: number;
  max: number;
  step: number;
  selectedKey: string | null;
  onSelectKey: (key: string) => void;
  onChangePoint?: (key: string, nextValue: number) => void;
  onPointClick?: (key: string) => void;
  disabled?: boolean;
  height?: number;
  eps?: number;
  formatValue: (v: number) => string;
  formatAxisTick?: (v: number) => string;
  formatDelta?: (delta: number) => string;
  unitLabel?: string;
  baselineLabel?: string;
  activeLabel?: string;
  hintText?: string;
}

interface YDomain {
  yMin: number;
  yMax: number;
  ticks: number[];
}

interface DragState {
  key: string;
  pointerId: number;
  startX: number;
  startY: number;
  defaultValue: number;
  lastEmitted: number;
  dragged: boolean;
  domain: YDomain;
}

function roundPrecise(v: number, digits = 6): number {
  const f = 10 ** digits;
  const r = Math.round(v * f) / f;
  return Object.is(r, -0) ? 0 : r;
}

function niceNumber(range: number): number {
  if (!Number.isFinite(range) || range <= 0) return 1;
  const exp = Math.floor(Math.log10(range));
  const frac = range / 10 ** exp;
  let niceFrac: number;
  if (frac <= 1.2) niceFrac = 1;
  else if (frac <= 2.2) niceFrac = 2;
  else if (frac <= 3.0) niceFrac = 2.5;
  else if (frac <= 5.5) niceFrac = 5;
  else niceFrac = 10;
  return roundPrecise(niceFrac * 10 ** exp, 6);
}

function computeYDomain(
  points: CurvePoint[],
  hardMin: number,
  hardMax: number,
  step: number
): YDomain {
  if (points.length === 0) {
    return { yMin: 0, yMax: 1, ticks: [0, 0.5, 1] };
  }

  let dataMin = Infinity;
  let dataMax = -Infinity;
  for (const p of points) {
    if (p.value < dataMin) dataMin = p.value;
    if (p.value > dataMax) dataMax = p.value;
    if (p.defaultValue < dataMin) dataMin = p.defaultValue;
    if (p.defaultValue > dataMax) dataMax = p.defaultValue;
  }

  const isSigned = hardMin < 0;
  let rawMin: number;
  let rawMax: number;

  if (isSigned) {
    // Always keep headroom below 0 and above peak so user can drag in both directions
    const posSpan = Math.max(dataMax, 0);
    const negSpan = Math.max(-dataMin, 0);
    const minTop = Math.max(40, step * 20);
    const minBot = Math.max(20, step * 15);
    rawMax = Math.min(hardMax, Math.max(posSpan + Math.max(20, posSpan * 0.25), minTop));
    rawMin = Math.max(hardMin, -Math.max(negSpan + Math.max(15, negSpan * 0.25), minBot));
  } else {
    rawMin = 0;
    const minCeiling =
      hardMax >= 100000
        ? Math.max(100000, step * 10)
        : hardMax <= 50
          ? 2
          : Math.max(10, step * 10);
    const headroom = dataMax <= 2 && hardMax <= 50 ? Math.max(dataMax * 1.35, 0.5) : dataMax * 1.22;
    rawMax = Math.min(hardMax, Math.max(headroom, minCeiling, dataMax + step * 2));
  }

  if (rawMax <= rawMin) {
    rawMax = Math.min(hardMax, rawMin + Math.max(step * 4, 1));
  }

  const tickStep = niceNumber((rawMax - rawMin) / 4);
  let yMin = isSigned
    ? Math.max(hardMin, roundPrecise(Math.floor(rawMin / tickStep) * tickStep))
    : 0;
  let yMax = roundPrecise(Math.ceil(rawMax / tickStep) * tickStep);

  // Respect hard ceiling if the nice rounded max overshoots significantly
  if (yMax > hardMax) {
    yMax = hardMax;
  }
  if (yMax <= yMin) {
    yMax = yMin + Math.max(tickStep, 1);
  }

  const ticks: number[] = [];
  const startTick = Math.ceil(yMin / tickStep) * tickStep;
  for (let t = startTick; t <= yMax + tickStep * 1e-6 && ticks.length < 12; t += tickStep) {
    const clean = roundPrecise(t, 6);
    if (clean >= yMin - 1e-9 && clean <= yMax + 1e-9) {
      if (ticks.length === 0 || Math.abs(clean - ticks[ticks.length - 1]) > tickStep * 1e-4) {
        ticks.push(clean);
      }
    }
  }
  if (ticks.length === 0 || Math.abs(ticks[0] - yMin) > tickStep * 0.25) {
    ticks.unshift(roundPrecise(yMin, 6));
  }
  if (Math.abs(ticks[ticks.length - 1] - yMax) > tickStep * 0.25) {
    ticks.push(roundPrecise(yMax, 6));
  }

  return { yMin, yMax, ticks };
}

function snapValue(
  raw: number,
  step: number,
  min: number,
  max: number,
  defaultValue: number
): number {
  const clamped = Math.max(min, Math.min(max, raw));
  // Subtle magnetic snap onto vanilla baseline when close
  if (
    defaultValue >= min &&
    defaultValue <= max &&
    Math.abs(clamped - defaultValue) <= step * 0.2
  ) {
    return defaultValue;
  }
  const decimals = step > 0 && step < 1 ? Math.min(6, Math.ceil(-Math.log10(step)) + 1) : 0;
  const snapped = Math.round(clamped / step) * step;
  const clean = roundPrecise(snapped, decimals);
  return Math.max(min, Math.min(max, clean));
}

export const InteractiveCurveChart: React.FC<InteractiveCurveChartProps> = ({
  points,
  accentColor,
  min,
  max,
  step,
  selectedKey,
  onSelectKey,
  onChangePoint,
  onPointClick,
  disabled = false,
  height = 212,
  eps = 1e-6,
  formatValue,
  formatAxisTick,
  formatDelta,
  unitLabel,
  baselineLabel = "默认曲线",
  activeLabel = "当前曲线",
  hintText,
}) => {
  const rawId = useId();
  const gradId = `curve-area-${rawId.replace(/[^a-zA-Z0-9_-]/g, "")}`;

  const containerRef = useRef<HTMLDivElement | null>(null);
  const svgRef = useRef<SVGSVGElement | null>(null);
  const dragRef = useRef<DragState | null>(null);

  const [containerWidth, setContainerWidth] = useState<number>(640);
  const [hoveredKey, setHoveredKey] = useState<string | null>(null);
  const [draggingKey, setDraggingKey] = useState<string | null>(null);
  const [lockedDomain, setLockedDomain] = useState<YDomain | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const measure = () => {
      const w = Math.floor(el.getBoundingClientRect().width);
      if (w > 0) setContainerWidth(w);
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const obs = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const w = Math.floor(entry.contentRect.width);
        if (w > 0) setContainerWidth(w);
      }
    });
    obs.observe(el);
    return () => obs.disconnect();
  }, []);

  const computedDomain = useMemo(
    () => computeYDomain(points, min, max, step),
    [points, min, max, step]
  );
  const domain = lockedDomain ?? computedDomain;

  const padLeft = 56;
  const padRight = 18;
  const padTop = 22;
  const padBottom = 30;
  const svgW = Math.max(280, containerWidth);
  const svgH = Math.max(150, height);
  const plotW = Math.max(120, svgW - padLeft - padRight);
  const plotH = Math.max(80, svgH - padTop - padBottom);

  const span = Math.max(1e-9, domain.yMax - domain.yMin);
  const xStep = points.length > 1 ? plotW / (points.length - 1) : 0;
  const hitRadius = Math.max(14, Math.min(18, xStep > 0 ? xStep * 0.48 : 16));

  const indexToX = (idx: number): number => {
    if (points.length <= 1) return padLeft + plotW / 2;
    return padLeft + (idx / (points.length - 1)) * plotW;
  };

  const valToY = (v: number): number => {
    const t = (v - domain.yMin) / span;
    const clampedT = Math.max(-0.08, Math.min(1.08, t));
    return padTop + plotH - clampedT * plotH;
  };

  const tickFormatter = formatAxisTick ?? formatValue;

  const plotted = useMemo(
    () =>
      points.map((p, idx) => ({
        point: p,
        idx,
        x: indexToX(idx),
        y: valToY(p.value),
        defY: valToY(p.defaultValue),
        modified: Math.abs(p.value - p.defaultValue) > eps,
      })),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [points, svgW, svgH, domain.yMin, domain.yMax, eps]
  );

  // Filter out ticks that would visually collide on Y-axis
  const visibleTicks = useMemo(() => {
    const out: { val: number; y: number }[] = [];
    for (const val of domain.ticks) {
      const y = valToY(val);
      if (out.length === 0 || Math.abs(y - out[out.length - 1].y) >= 16) {
        out.push({ val, y });
      }
    }
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [domain.ticks, domain.yMin, domain.yMax, plotH]);

  const baselinePolyline = plotted.map((p) => `${p.x.toFixed(1)},${p.defY.toFixed(1)}`).join(" ");
  const activePolyline = plotted.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");

  const zeroY = Math.max(padTop, Math.min(padTop + plotH, valToY(0)));
  const areaPath = useMemo(() => {
    if (plotted.length === 0) return "";
    const first = plotted[0];
    const last = plotted[plotted.length - 1];
    const lineSegs = plotted.map((p) => `L ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(" ");
    return `M ${first.x.toFixed(1)} ${zeroY.toFixed(1)} ${lineSegs} L ${last.x.toFixed(1)} ${zeroY.toFixed(1)} Z`;
  }, [plotted, zeroY]);

  const handlePointerDown = (
    e: React.PointerEvent<SVGGElement>,
    point: CurvePoint
  ) => {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    e.stopPropagation();
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      /* ignore */
    }
    dragRef.current = {
      key: point.key,
      pointerId: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      defaultValue: point.defaultValue,
      lastEmitted: point.value,
      dragged: false,
      domain,
    };
  };

  const handlePointerMove = (e: React.PointerEvent<SVGGElement>, point: CurvePoint) => {
    const st = dragRef.current;
    if (!st || st.key !== point.key || st.pointerId !== e.pointerId) return;
    if (disabled) return;

    const dy = e.clientY - st.startY;
    if (!st.dragged) {
      if (Math.abs(dy) < 3) return;
      st.dragged = true;
      if (document.activeElement instanceof HTMLElement) {
        document.activeElement.blur();
      }
      setDraggingKey(point.key);
      setLockedDomain(st.domain);
      onSelectKey(point.key);
    }

    const svgEl = svgRef.current;
    if (!svgEl) return;
    const rect = svgEl.getBoundingClientRect();
    const relY = e.clientY - rect.top;
    const clampedRelY = Math.max(padTop, Math.min(padTop + plotH, relY));
    const t = (padTop + plotH - clampedRelY) / plotH;
    const dSpan = Math.max(1e-9, st.domain.yMax - st.domain.yMin);
    const rawVal = st.domain.yMin + t * dSpan;
    const dragMin = Math.max(min, st.domain.yMin);
    const dragMax = Math.min(max, st.domain.yMax);
    const nextVal = snapValue(rawVal, step, dragMin, dragMax, st.defaultValue);

    if (Math.abs(nextVal - st.lastEmitted) > 1e-9) {
      st.lastEmitted = nextVal;
      onChangePoint?.(point.key, nextVal);
    }
  };

  const finishPointer = (
    e: React.PointerEvent<SVGGElement>,
    point: CurvePoint,
    allowClick: boolean
  ) => {
    const st = dragRef.current;
    if (!st || st.key !== point.key || st.pointerId !== e.pointerId) return;
    try {
      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
    } catch {
      /* ignore */
    }
    const wasDragged = st.dragged;
    const dist = Math.hypot(e.clientX - st.startX, e.clientY - st.startY);
    dragRef.current = null;
    setDraggingKey(null);
    setLockedDomain(null);

    if (allowClick && !wasDragged && dist < 4) {
      onSelectKey(point.key);
      onPointClick?.(point.key);
    }
  };

  const activePlotted = useMemo(() => {
    if (draggingKey) return plotted.find((p) => p.point.key === draggingKey) ?? null;
    if (hoveredKey) return plotted.find((p) => p.point.key === hoveredKey) ?? null;
    return null;
  }, [draggingKey, hoveredKey, plotted]);

  const selectedPlotted = useMemo(
    () => (selectedKey ? plotted.find((p) => p.point.key === selectedKey) ?? null : null),
    [selectedKey, plotted]
  );

  const draggingPlotted = useMemo(
    () => (draggingKey ? plotted.find((p) => p.point.key === draggingKey) ?? null : null),
    [draggingKey, plotted]
  );

  const tooltipPlotted = !draggingKey && hoveredKey ? activePlotted : null;

  const renderDeltaText = (p: CurvePoint): string | null => {
    const delta = p.value - p.defaultValue;
    if (Math.abs(delta) <= eps) return null;
    if (formatDelta) return formatDelta(delta);
    const sign = delta > 0 ? "+" : "";
    return `${sign}${formatValue(delta)}`;
  };

  if (points.length === 0) {
    return (
      <div className="h-32 rounded-lg bg-[#090e18] border border-[#1e2c43] flex items-center justify-center text-xs text-slate-500">
        暂无曲线数据
      </div>
    );
  }

  return (
    <div className="rounded-lg bg-[#090e18] border border-[#1e2c43] overflow-hidden select-none">
      {/* Compact Legend Strip */}
      <div className="px-3 py-1.5 bg-[#0c1320] border-b border-[#192438] flex flex-wrap items-center justify-between gap-2 text-[10px]">
        <div className="flex items-center gap-3 text-slate-400">
          <span className="inline-flex items-center gap-1.5 text-slate-200">
            <span
              className="w-2.5 h-2.5 rounded-full inline-block"
              style={{ backgroundColor: accentColor }}
            />
            <span>{activeLabel}</span>
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-4 border-t border-dashed border-slate-500 inline-block" />
            <span>{baselineLabel}</span>
          </span>
          {unitLabel && <span className="text-slate-500 font-mono">{unitLabel}</span>}
        </div>
        <span className="text-slate-500">
          {hintText ??
            (disabled
              ? "只读曲线 · 点击圆点查看对应波次"
              : "上下拖动圆点调曲线 · 点击圆点输入精确值")}
        </span>
      </div>

      {/* Responsive SVG Canvas + Overlay Tooltip */}
      <div ref={containerRef} className="relative w-full">
        <svg
          ref={svgRef}
          width={svgW}
          height={svgH}
          viewBox={`0 0 ${svgW} ${svgH}`}
          className="block w-full"
          style={{ touchAction: disabled ? "auto" : "none" }}
          onPointerLeave={() => {
            if (!draggingKey) setHoveredKey(null);
          }}
        >
          <defs>
            <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={accentColor} stopOpacity={0.28} />
              <stop offset="100%" stopColor={accentColor} stopOpacity={0.02} />
            </linearGradient>
          </defs>

          {/* Horizontal Y-Axis Gridlines & Labels */}
          {visibleTicks.map(({ val, y }) => {
            const isZero = Math.abs(val) < 1e-9 && domain.yMin < 0 && domain.yMax > 0;
            return (
              <g key={val}>
                <line
                  x1={padLeft}
                  y1={y}
                  x2={svgW - padRight}
                  y2={y}
                  stroke={isZero ? "#2f4363" : "#182336"}
                  strokeWidth={isZero ? 1.25 : 1}
                  strokeDasharray={isZero ? undefined : "2 3"}
                />
                <text
                  x={padLeft - 8}
                  y={y + 3.5}
                  textAnchor="end"
                  className="fill-slate-400 font-mono"
                  style={{ fontSize: 10 }}
                >
                  {tickFormatter(val)}
                </text>
              </g>
            );
          })}

          {/* Subtle Vertical Guides at Each Round */}
          {plotted.map(({ point, x }) => (
            <line
              key={`vg-${point.key}`}
              x1={x}
              y1={padTop}
              x2={x}
              y2={padTop + plotH}
              stroke="#121b2b"
              strokeWidth={1}
            />
          ))}

          {/* Selected / Hovered Vertical Crosshair */}
          {selectedPlotted && (
            <line
              x1={selectedPlotted.x}
              y1={padTop}
              x2={selectedPlotted.x}
              y2={padTop + plotH}
              stroke={accentColor}
              strokeOpacity={0.35}
              strokeWidth={1.25}
              strokeDasharray="3 3"
            />
          )}
          {hoveredKey &&
            hoveredKey !== selectedKey &&
            activePlotted && (
              <line
                x1={activePlotted.x}
                y1={padTop}
                x2={activePlotted.x}
                y2={padTop + plotH}
                stroke="#64748b"
                strokeOpacity={0.35}
                strokeWidth={1}
                strokeDasharray="3 3"
              />
            )}

          {/* Area Gradient Fill under Active Curve */}
          {areaPath && <path d={areaPath} fill={`url(#${gradId})`} pointerEvents="none" />}

          {/* Dashed Vanilla Baseline Curve */}
          {plotted.length > 1 && (
            <polyline
              points={baselinePolyline}
              fill="none"
              stroke="#64748b"
              strokeOpacity={0.72}
              strokeWidth={1.5}
              strokeDasharray="4 4"
              pointerEvents="none"
            />
          )}

          {/* Active Custom Curve */}
          {plotted.length > 1 && (
            <polyline
              points={activePolyline}
              fill="none"
              stroke={accentColor}
              strokeWidth={2.25}
              strokeLinejoin="round"
              strokeLinecap="round"
              pointerEvents="none"
            />
          )}

          {/* Baseline Reference Marker on Hovered/Selected Modified Point */}
          {(activePlotted ?? selectedPlotted) &&
            (activePlotted ?? selectedPlotted)!.modified && (
              <g pointerEvents="none">
                <line
                  x1={(activePlotted ?? selectedPlotted)!.x}
                  y1={(activePlotted ?? selectedPlotted)!.defY}
                  x2={(activePlotted ?? selectedPlotted)!.x}
                  y2={(activePlotted ?? selectedPlotted)!.y}
                  stroke={accentColor}
                  strokeOpacity={0.45}
                  strokeWidth={1.25}
                  strokeDasharray="2 2"
                />
                <circle
                  cx={(activePlotted ?? selectedPlotted)!.x}
                  cy={(activePlotted ?? selectedPlotted)!.defY}
                  r={3}
                  fill="#090e18"
                  stroke="#94a3b8"
                  strokeWidth={1.5}
                />
              </g>
            )}

          {/* X-Axis Round Labels */}
          {plotted.map(({ point, x }) => {
            const isSel = point.key === selectedKey;
            const isHov = point.key === hoveredKey;
            const isBoss = Boolean(point.badge);
            return (
              <text
                key={`xl-${point.key}`}
                x={x}
                y={svgH - 10}
                textAnchor="middle"
                onClick={() => {
                  onSelectKey(point.key);
                  onPointClick?.(point.key);
                }}
                className="font-mono cursor-pointer"
                style={{
                  fontSize: 10,
                  fontWeight: isSel ? 700 : 500,
                  fill: isSel
                    ? accentColor
                    : isHov
                      ? "#e2e8f0"
                      : isBoss
                        ? "#c4b5fd"
                        : "#64748b",
                }}
              >
                {point.label}
              </text>
            );
          })}

          {/* Interactive Control Points */}
          {plotted.map(({ point, x, y, modified }) => {
            const isSel = point.key === selectedKey;
            const isHov = point.key === hoveredKey;
            const isDrag = point.key === draggingKey;
            const cursor = disabled ? "pointer" : isDrag ? "grabbing" : "ns-resize";

            return (
              <g
                key={`pt-${point.key}`}
                style={{ cursor, touchAction: disabled ? "auto" : "none" }}
                onPointerEnter={() => {
                  if (!draggingKey) setHoveredKey(point.key);
                }}
                onPointerDown={(e) => handlePointerDown(e, point)}
                onPointerMove={(e) => handlePointerMove(e, point)}
                onPointerUp={(e) => finishPointer(e, point, true)}
                onPointerCancel={(e) => finishPointer(e, point, false)}
              >
                {/* Selected / Dragging Halo */}
                {(isSel || isDrag) && (
                  <circle
                    cx={x}
                    cy={y}
                    r={isDrag ? 12 : 10}
                    fill={accentColor}
                    fillOpacity={isDrag ? 0.28 : 0.2}
                    pointerEvents="none"
                  />
                )}

                {/* Visual Control Dot */}
                {isSel || isDrag ? (
                  <>
                    <circle
                      cx={x}
                      cy={y}
                      r={6.5}
                      fill="#090e18"
                      stroke={accentColor}
                      strokeWidth={2}
                      pointerEvents="none"
                    />
                    <circle
                      cx={x}
                      cy={y}
                      r={3.4}
                      fill={accentColor}
                      pointerEvents="none"
                    />
                  </>
                ) : modified ? (
                  <>
                    <circle
                      cx={x}
                      cy={y}
                      r={isHov ? 8 : 6.8}
                      fill="none"
                      stroke={accentColor}
                      strokeOpacity={isHov ? 0.7 : 0.4}
                      strokeWidth={1.25}
                      pointerEvents="none"
                    />
                    <circle
                      cx={x}
                      cy={y}
                      r={isHov ? 5.2 : 4.6}
                      fill={accentColor}
                      stroke="#090e18"
                      strokeWidth={1.75}
                      pointerEvents="none"
                    />
                  </>
                ) : (
                  <circle
                    cx={x}
                    cy={y}
                    r={isHov ? 5 : 3.7}
                    fill={isHov ? accentColor : "#0f172a"}
                    stroke={accentColor}
                    strokeWidth={1.8}
                    pointerEvents="none"
                  />
                )}

                {/* Large Invisible Hit Target (>= 14px radius) */}
                <circle cx={x} cy={y} r={hitRadius} fill="transparent" />
              </g>
            );
          })}

          {/* Crisp Floating Value Pill Above Dragged Dot */}
          {draggingPlotted && (() => {
            const labelText = `${draggingPlotted.point.label}: ${formatValue(draggingPlotted.point.value)}`;
            const pillW = Math.max(66, labelText.length * 6.8 + 16);
            const pillH = 22;
            const pillX = Math.max(
              padLeft,
              Math.min(svgW - padRight - pillW, draggingPlotted.x - pillW / 2)
            );
            const aboveY = draggingPlotted.y - pillH - 12;
            const pillY = aboveY >= 4 ? aboveY : draggingPlotted.y + 14;
            return (
              <g pointerEvents="none">
                <rect
                  x={pillX}
                  y={pillY}
                  width={pillW}
                  height={pillH}
                  rx={5}
                  fill="#0b1322"
                  stroke={accentColor}
                  strokeWidth={1.25}
                />
                <text
                  x={pillX + pillW / 2}
                  y={pillY + 14.5}
                  textAnchor="middle"
                  className="font-mono font-semibold"
                  style={{ fontSize: 11, fill: "#f8fafc" }}
                >
                  {labelText}
                </text>
              </g>
            );
          })()}
        </svg>

        {/* Rich Hover Tooltip Card (HTML overlay, edge-clamped, non-blocking) */}
        {tooltipPlotted && (() => {
          const p = tooltipPlotted.point;
          const deltaStr = renderDeltaText(p);
          const placeLeft = tooltipPlotted.x > svgW * 0.56;
          const cardW = 216;
          const leftPx = placeLeft
            ? Math.max(8, tooltipPlotted.x - cardW - 12)
            : Math.min(svgW - cardW - 8, tooltipPlotted.x + 14);
          const topPx = Math.max(8, Math.min(svgH - 92, tooltipPlotted.y - 26));
          return (
            <div
              className="pointer-events-none absolute z-20 w-[216px] rounded-md bg-[#0b1220]/95 border border-[#2d3f5e] shadow-xl px-2.5 py-2 text-[11px] backdrop-blur-sm"
              style={{ left: `${leftPx}px`, top: `${topPx}px` }}
            >
              <div className="flex items-center justify-between gap-1.5 mb-1">
                <div className="flex items-center gap-1.5">
                  <span className="font-mono font-semibold text-slate-100">{p.label}</span>
                  {p.badge && (
                    <span className="px-1 py-0.2 rounded bg-purple-500/20 border border-purple-400/35 text-[9px] text-purple-200">
                      {p.badge}
                    </span>
                  )}
                </div>
                {tooltipPlotted.modified ? (
                  <span
                    className="px-1 py-0.2 rounded text-[9px] font-medium"
                    style={{
                      backgroundColor: `${accentColor}24`,
                      color: accentColor,
                    }}
                  >
                    已修改
                  </span>
                ) : (
                  <span className="text-[9px] text-slate-500">原版默认</span>
                )}
              </div>

              <div className="flex items-baseline justify-between gap-2 font-mono">
                <span className="text-sm font-semibold" style={{ color: accentColor }}>
                  {formatValue(p.value)}
                </span>
                {deltaStr && (
                  <span className="text-[10px] text-slate-300">{deltaStr}</span>
                )}
              </div>

              <div className="text-[10px] text-slate-400 font-mono mt-0.5">
                默认 {formatValue(p.defaultValue)}
              </div>

              {p.subInfo && (
                <div className="text-[10px] text-slate-300/90 mt-1 pt-1 border-t border-[#1e2c44] leading-snug">
                  {p.subInfo}
                </div>
              )}
            </div>
          );
        })()}
      </div>
    </div>
  );
};
