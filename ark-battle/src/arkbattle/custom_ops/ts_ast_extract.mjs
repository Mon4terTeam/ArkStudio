#!/usr/bin/env node
/**
 * Deterministic TypeScript Compiler API AST extractor for QuickJS-NG custom operator scripts.
 *
 * Reads JS/TS source from stdin and outputs a structured JSON execution graph:
 *   - All `ark.on("<event>", callback)` registrations
 *   - Control-flow branches (`if` / `else if` / `else` / `switch` / ternary / loops with gameplay)
 *   - Gameplay-affecting `ark.*` API calls with literal/symbolic argument extraction
 *   - Same-file helper function inlining with cycle protection & parameter substitution
 *   - Direct in-place proxy mutations (`mod.value = ...`, `mod.cancel(...)`, `atkInfo.* = ...`)
 *   - Value-returning overrides (`return ...` in `overrideAttr`, `overrideBlockRadius`, etc.)
 *   - Cross-references (`buffKeys`, `buffRefs`, `tokenKeys`, `projectileKeys`, `nonDeterministicCalls`)
 *   - Skips pure telemetry (`incMetric`, `setMetric`, `pushEvent`, `log`) from primary graph
 */

import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);

// Resolve TypeScript from apps/operator-blueprint/node_modules/typescript
const TS_CANDIDATES = [
  path.resolve(__dirname, "../../../../apps/operator-blueprint/node_modules/typescript"),
  path.resolve(process.cwd(), "apps/operator-blueprint/node_modules/typescript"),
  "typescript",
];

let ts = null;
for (const cand of TS_CANDIDATES) {
  try {
    ts = require(cand);
    break;
  } catch {
    // try next
  }
}
if (!ts) {
  process.stderr.write("Failed to load TypeScript compiler API\n");
  process.exit(2);
}

const TELEMETRY_APIS = new Set(["incMetric", "setMetric", "pushEvent", "log"]);
const QUERY_ONLY_APIS = new Set([
  "frame",
  "getEntity",
  "listOperators",
  "listTokens",
  "listTraps",
  "listEnemies",
  "listAllChars",
  "listProjectiles",
  "getProjectile",
  "getBlockedEnemies",
  "getBlocker",
  "getFieldNumber",
  "getFieldString",
]);
const GEOMETRY_APIS = new Set(["dist", "pointToSegmentDist", "pointInPolygon"]);
const BUFF_APIS = new Set(["addBuff", "removeBuff", "hasBuff"]);
const SUMMON_APIS = new Set(["spawnToken", "spawnEnemy"]);
const PROJECTILE_APIS = new Set([
  "spawnStaticProjectile",
  "setProjectileTrajectory",
  "clearProjectileTrajectory",
  "setProjectileLifeTime",
  "stopProjectile",
]);
const COMBAT_APIS = new Set([
  "dealDamage",
  "dealRawDamage",
  "dealElementDamage",
  "dealCustomElementDamage",
  "heal",
  "modifySp",
]);
const STATE_APIS = new Set([
  "watchAttributes",
  "watchBlock",
  "setHp",
  "setEs",
  "setMaxEsRatio",
  "setMotionMode",
  "resetMotionMode",
  "finishEntity",
  "setFieldNumber",
  "stageSchedule",
  "stageCancelScheduled",
  "setUnitPursuit",
  "clearUnitPursuit",
]);
const VALUE_RETURN_EVENTS = new Set([
  "overrideAttr",
  "overrideBlockRadius",
  "overrideMotionBlock",
  "beforeSetHp",
  "queryMaxEs",
  "actionNode",
]);

function readStdin() {
  return fs.readFileSync(0, "utf8");
}

function getLine(sf, pos) {
  return sf.getLineAndCharacterOfPosition(pos).line + 1;
}

function cleanText(sf, node) {
  return node.getText(sf).replace(/\s+/g, " ").trim();
}

function isUndefinedExpr(node) {
  if (!node) return true;
  if (ts.isIdentifier(node) && node.text === "undefined") return true;
  if (node.kind === ts.SyntaxKind.NullKeyword) return true;
  return false;
}

function extractLiteral(node, paramEnv) {
  if (!node) return null;
  if (ts.isParenthesizedExpression(node)) return extractLiteral(node.expression, paramEnv);
  if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
    return { kind: "string", value: node.text };
  }
  if (ts.isNumericLiteral(node)) {
    return { kind: "number", value: Number(node.text) };
  }
  if (node.kind === ts.SyntaxKind.TrueKeyword) return { kind: "boolean", value: true };
  if (node.kind === ts.SyntaxKind.FalseKeyword) return { kind: "boolean", value: false };
  if (node.kind === ts.SyntaxKind.NullKeyword) return { kind: "null", value: null };
  if (ts.isPrefixUnaryExpression(node) && node.operator === ts.SyntaxKind.MinusToken && ts.isNumericLiteral(node.operand)) {
    return { kind: "number", value: -Number(node.operand.text) };
  }
  if (ts.isIdentifier(node) && paramEnv && paramEnv.has(node.text)) {
    return paramEnv.get(node.text);
  }
  return null;
}

function formatArg(sf, node, paramEnv) {
  const lit = extractLiteral(node, paramEnv);
  if (lit) {
    if (lit.kind === "string") return { text: JSON.stringify(lit.value), literal: lit.value, literalKind: "string" };
    if (lit.kind === "number" || lit.kind === "boolean" || lit.kind === "null") {
      return { text: String(lit.value), literal: lit.value, literalKind: lit.kind };
    }
    if (lit.kind === "expr") {
      return { text: lit.text, literal: null, literalKind: "expr" };
    }
  }
  if (ts.isObjectLiteralExpression(node) && paramEnv && paramEnv.size > 0) {
    const parts = node.properties.map((prop) => {
      if (ts.isShorthandPropertyAssignment(prop) && paramEnv.has(prop.name.text)) {
        const v = paramEnv.get(prop.name.text);
        const vtxt = v.kind === "string" ? JSON.stringify(v.value) : v.kind === "expr" ? v.text : String(v.value);
        return `${prop.name.text}: ${vtxt}`;
      }
      if (ts.isPropertyAssignment(prop)) {
        const pName = cleanText(sf, prop.name);
        const pVal = formatArg(sf, prop.initializer, paramEnv).text;
        return `${pName}: ${pVal}`;
      }
      return cleanText(sf, prop);
    });
    const txt = `{ ${parts.join(", ")} }`;
    return { text: txt.length > 90 ? txt.slice(0, 87) + "..." : txt, literal: null, literalKind: "expr" };
  }
  const txt = cleanText(sf, node);
  return { text: txt.length > 90 ? txt.slice(0, 87) + "..." : txt, literal: null, literalKind: "expr" };
}

function getArkCallName(expr) {
  if (
    ts.isPropertyAccessExpression(expr) &&
    ts.isIdentifier(expr.expression) &&
    expr.expression.text === "ark"
  ) {
    return expr.name.text;
  }
  return null;
}

function classifyArkApi(apiName) {
  if (SUMMON_APIS.has(apiName)) return "summon";
  if (PROJECTILE_APIS.has(apiName)) return "projectile";
  if (BUFF_APIS.has(apiName)) return "buff";
  if (COMBAT_APIS.has(apiName)) return "combat";
  if (STATE_APIS.has(apiName)) return "state";
  if (GEOMETRY_APIS.has(apiName)) return "geometry";
  return "api";
}

function isProxyRootExpr(sf, expr, proxyVars) {
  if (ts.isIdentifier(expr)) {
    return proxyVars.has(expr.text);
  }
  if (ts.isPropertyAccessExpression(expr)) {
    const prop = expr.name.text;
    if (prop === "mod" || prop === "modifier" || prop === "atkInfo") {
      return true;
    }
  }
  return false;
}

function collectConditionRefs(sf, expr, paramEnv, handlerCtx) {
  const foundBuffs = [];
  const foundGeoms = [];
  function walk(n) {
    if (!n) return;
    if (ts.isCallExpression(n)) {
      const api = getArkCallName(n.expression);
      if (api === "hasBuff" && n.arguments.length >= 2) {
        const bArg = formatArg(sf, n.arguments[1], paramEnv);
        if (bArg.literalKind === "string") {
          foundBuffs.push({
            key: bArg.literal,
            role: "check",
            line: getLine(sf, n.getStart(sf)),
          });
        }
      } else if (api && GEOMETRY_APIS.has(api)) {
        foundGeoms.push({
          api: `ark.${api}`,
          args: n.arguments.map((a) => formatArg(sf, a, paramEnv)),
          line: getLine(sf, n.getStart(sf)),
        });
      }
    }
    ts.forEachChild(n, walk);
  }
  walk(expr);
  return { foundBuffs, foundGeoms };
}

function tryEvalSimpleCondition(expr, paramEnv) {
  if (!paramEnv || paramEnv.size === 0) return undefined;
  if (ts.isParenthesizedExpression(expr)) return tryEvalSimpleCondition(expr.expression, paramEnv);
  if (ts.isBinaryExpression(expr)) {
    const op = expr.operatorToken.kind;
    if (op === ts.SyntaxKind.EqualsEqualsEqualsToken || op === ts.SyntaxKind.ExclamationEqualsEqualsToken) {
      const l = extractLiteral(expr.left, paramEnv);
      const r = extractLiteral(expr.right, paramEnv);
      if (l && r && l.kind !== "expr" && r.kind !== "expr") {
        const eq = l.value === r.value;
        return op === ts.SyntaxKind.EqualsEqualsEqualsToken ? eq : !eq;
      }
    }
  }
  return undefined;
}

function extractScriptAst(sourceText) {
  const sf = ts.createSourceFile("script.ts", sourceText, ts.ScriptTarget.ES2022, true, ts.ScriptKind.TS);

  const helpers = new Map();
  const topLevelVars = new Set();
  const nonDeterministicCalls = [];
  const allBuffRefs = [];
  const tokenKeys = new Set();
  const projectileKeys = new Set();
  const buffKeys = new Set();

  // Pass 1: collect top-level helper functions, module vars & detect non-deterministic APIs
  for (const stmt of sf.statements) {
    if (ts.isVariableStatement(stmt)) {
      for (const decl of stmt.declarationList.declarations) {
        if (ts.isIdentifier(decl.name)) {
          topLevelVars.add(decl.name.text);
        }
      }
    }
  }
  function scanGlobal(node) {
    if (ts.isCallExpression(node)) {
      const txt = cleanText(sf, node.expression);
      if (txt === "Math.random" || txt === "Date.now" || txt === "performance.now") {
        nonDeterministicCalls.push({ call: txt, line: getLine(sf, node.getStart(sf)) });
      }
    }
    if (ts.isNewExpression(node)) {
      const txt = cleanText(sf, node.expression);
      if (txt === "Date") {
        nonDeterministicCalls.push({ call: "new Date()", line: getLine(sf, node.getStart(sf)) });
      }
    }
    ts.forEachChild(node, scanGlobal);
  }
  scanGlobal(sf);

  for (const stmt of sf.statements) {
    if (ts.isFunctionDeclaration(stmt) && stmt.name && stmt.body) {
      helpers.set(stmt.name.text, {
        name: stmt.name.text,
        params: stmt.parameters.map((p) => (ts.isIdentifier(p.name) ? p.name.text : cleanText(sf, p.name))),
        body: stmt.body,
        startLine: getLine(sf, stmt.getStart(sf)),
        endLine: getLine(sf, stmt.getEnd()),
      });
    } else if (ts.isVariableStatement(stmt)) {
      for (const decl of stmt.declarationList.declarations) {
        if (
          ts.isIdentifier(decl.name) &&
          decl.initializer &&
          (ts.isArrowFunction(decl.initializer) || ts.isFunctionExpression(decl.initializer))
        ) {
          helpers.set(decl.name.text, {
            name: decl.name.text,
            params: decl.initializer.parameters.map((p) =>
              ts.isIdentifier(p.name) ? p.name.text : cleanText(sf, p.name)
            ),
            body: decl.initializer.body,
            startLine: getLine(sf, stmt.getStart(sf)),
            endLine: getLine(sf, stmt.getEnd()),
          });
        }
      }
    }
  }

  // Pass 2: collect all `ark.on("<event>", cb)` registrations
  const handlers = [];
  let globalHandlerSeq = 0;

  function findRegistrations(node) {
    if (ts.isCallExpression(node)) {
      const api = getArkCallName(node.expression);
      if (api === "on" && node.arguments.length >= 2) {
        const evLit = extractLiteral(node.arguments[0], null);
        const cb = node.arguments[1];
        if (
          evLit &&
          evLit.kind === "string" &&
          (ts.isArrowFunction(cb) || ts.isFunctionExpression(cb))
        ) {
          globalHandlerSeq += 1;
          handlers.push(extractHandler(evLit.value, cb, node, globalHandlerSeq));
          return; // don't recurse into callback looking for registrations
        }
      }
    }
    ts.forEachChild(node, findRegistrations);
  }

  function extractHandler(eventName, cb, regCall, hSeq) {
    const params = cb.parameters.map((p) => (ts.isIdentifier(p.name) ? p.name.text : cleanText(sf, p.name)));
    const startLine = getLine(sf, regCall.getStart(sf));
    const endLine = getLine(sf, regCall.getEnd());

    const nodes = [];
    const edges = [];
    let nSeq = 0;
    let eSeq = 0;
    let telemetrySkipped = 0;
    const handlerPrefix = `h${hSeq}_${eventName}`;

    function mkId(kindTag) {
      nSeq += 1;
      return `${handlerPrefix}_${kindTag}_${nSeq}`;
    }

    function addNode(obj) {
      nodes.push(obj);
      return obj.id;
    }

    function addEdge(source, target, edgeType = "exec", label = "") {
      if (!source || !target || source === target) return;
      eSeq += 1;
      edges.push({
        id: `${handlerPrefix}_e_${eSeq}`,
        source,
        target,
        edgeType,
        label,
      });
    }

    const rootId = addNode({
      id: mkId("ev"),
      kind: "event",
      event: eventName,
      params,
      line: startLine,
      endLine,
      label: `ark.on("${eventName}")`,
    });

    // Track local aliases to live C++ proxy objects (mod / atkInfo)
    const proxyVars = new Set();
    if (eventName === "calculateDamage" && params.length >= 3) {
      proxyVars.add(params[2]);
    }

    // Track geometry variables defined via ark.pointInPolygon / pointToSegmentDist / dist
    function extractExprEffects(expr, prevIds, paramEnv, callStack, localProxies) {
      if (!expr) return { tails: prevIds, produced: false };

      // Check for ternary expression with gameplay side effects
      if (ts.isConditionalExpression(expr)) {
        const evalRes = tryEvalSimpleCondition(expr.condition, paramEnv);
        if (evalRes === true) {
          return extractExprEffects(expr.whenTrue, prevIds, paramEnv, callStack, localProxies);
        }
        if (evalRes === false) {
          return extractExprEffects(expr.whenFalse, prevIds, paramEnv, callStack, localProxies);
        }
        const subT = probeExprEffects(expr.whenTrue, paramEnv, callStack, localProxies);
        const subF = probeExprEffects(expr.whenFalse, paramEnv, callStack, localProxies);
        if (subT || subF) {
          const cid = mkId("cond");
          const condTxt = cleanText(sf, expr.condition);
          addNode({
            id: cid,
            kind: "cond",
            condKind: "ternary",
            expr: condTxt,
            line: getLine(sf, expr.getStart(sf)),
            label: `条件：${condTxt}`,
          });
          for (const p of prevIds) addEdge(p, cid, "exec", "");
          const rT = extractExprEffects(expr.whenTrue, [cid], paramEnv, callStack, localProxies);
          const rF = extractExprEffects(expr.whenFalse, [cid], paramEnv, callStack, localProxies);
          // Tag branch edge labels
          relabelFirstEdge(cid, rT.firstAdded, "是");
          relabelFirstEdge(cid, rF.firstAdded, "否");
          return { tails: [...rT.tails, ...rF.tails], produced: true, firstAdded: cid };
        }
        return { tails: prevIds, produced: false };
      }

      // Direct assignment to proxy field (e.g. mod.value = mod.value * 1.25)
      if (ts.isBinaryExpression(expr) && isAssignmentOp(expr.operatorToken.kind)) {
        if (ts.isPropertyAccessExpression(expr.left) && isProxyRootExpr(sf, expr.left.expression, localProxies)) {
          const targetTxt = cleanText(sf, expr.left);
          const opTxt = expr.operatorToken.getText(sf);
          const rhsTxt = cleanText(sf, expr.right);
          const mid = mkId("mut");
          addNode({
            id: mid,
            kind: "mutate",
            target: targetTxt,
            operator: opTxt,
            expr: rhsTxt,
            line: getLine(sf, expr.getStart(sf)),
            label: `${targetTxt} ${opTxt} ${rhsTxt}`,
          });
          for (const p of prevIds) addEdge(p, mid, "exec", "");
          return { tails: [mid], produced: true, firstAdded: mid };
        }
        return extractExprEffects(expr.right, prevIds, paramEnv, callStack, localProxies);
      }

      // Call expressions
      if (ts.isCallExpression(expr)) {
        // 1) ark.* call
        const api = getArkCallName(expr.expression);
        if (api) {
          if (TELEMETRY_APIS.has(api)) {
            telemetrySkipped += 1;
            return { tails: prevIds, produced: false };
          }
          if (QUERY_ONLY_APIS.has(api)) {
            return { tails: prevIds, produced: false };
          }
          const line = getLine(sf, expr.getStart(sf));
          const args = expr.arguments.map((a) => formatArg(sf, a, paramEnv));

          if (api === "hasBuff") {
            if (args.length >= 2 && args[1].literalKind === "string") {
              buffKeys.add(args[1].literal);
              allBuffRefs.push({
                key: args[1].literal,
                role: "check",
                event: eventName,
                nodeId: prevIds[0] || rootId,
                line,
              });
            }
            return { tails: prevIds, produced: false };
          }

          const category = classifyArkApi(api);
          const aid = mkId("act");
          const nodeObj = {
            id: aid,
            kind: "action",
            api: `ark.${api}`,
            apiName: api,
            category,
            args: args.map((a) => a.text),
            literalArgs: args.map((a) => (a.literalKind !== "expr" ? a.literal : null)),
            line,
            label: `ark.${api}(${args.map((a) => a.text).join(", ")})`,
          };

          if (api === "spawnToken" && args.length >= 1 && args[0].literalKind === "string") {
            tokenKeys.add(args[0].literal);
            nodeObj.tokenKey = args[0].literal;
          }
          if (api === "spawnStaticProjectile" && args.length >= 1 && args[0].literalKind === "string") {
            projectileKeys.add(args[0].literal);
            nodeObj.projectileKey = args[0].literal;
          }
          if (api === "addBuff" && args.length >= 2 && args[1].literalKind === "string") {
            buffKeys.add(args[1].literal);
            nodeObj.buffKey = args[1].literal;
            allBuffRefs.push({ key: args[1].literal, role: "apply", event: eventName, nodeId: aid, line });
          }
          if (api === "removeBuff" && args.length >= 2 && args[1].literalKind === "string") {
            buffKeys.add(args[1].literal);
            nodeObj.buffKey = args[1].literal;
            allBuffRefs.push({ key: args[1].literal, role: "remove", event: eventName, nodeId: aid, line });
          }

          addNode(nodeObj);
          for (const p of prevIds) addEdge(p, aid, "exec", "");
          return { tails: [aid], produced: true, firstAdded: aid };
        }

        // 2) Proxy method call e.g. mod.cancel(...)
        if (
          ts.isPropertyAccessExpression(expr.expression) &&
          isProxyRootExpr(sf, expr.expression.expression, localProxies) &&
          expr.expression.name.text === "cancel"
        ) {
          const line = getLine(sf, expr.getStart(sf));
          const args = expr.arguments.map((a) => formatArg(sf, a, paramEnv));
          const mid = mkId("mut");
          const targetTxt = cleanText(sf, expr.expression);
          addNode({
            id: mid,
            kind: "mutate",
            target: targetTxt,
            operator: "call",
            args: args.map((a) => a.text),
            line,
            label: `${targetTxt}(${args.map((a) => a.text).join(", ")})`,
          });
          for (const p of prevIds) addEdge(p, mid, "exec", "");
          return { tails: [mid], produced: true, firstAdded: mid };
        }

        // 3) Same-file helper function call (inline with cycle protection)
        if (ts.isIdentifier(expr.expression) && helpers.has(expr.expression.text)) {
          const fnName = expr.expression.text;
          const helper = helpers.get(fnName);
          const line = getLine(sf, expr.getStart(sf));
          if (callStack.has(fnName)) {
            const rid = mkId("act");
            addNode({
              id: rid,
              kind: "action",
              api: `helper.${fnName}`,
              apiName: fnName,
              category: "helper_cycle",
              args: expr.arguments.map((a) => formatArg(sf, a, paramEnv).text),
              line,
              label: `递归调用 ${fnName}(...)`,
            });
            for (const p of prevIds) addEdge(p, rid, "exec", "");
            return { tails: [rid], produced: true, firstAdded: rid };
          }
          const nextEnv = new Map();
          for (let i = 0; i < helper.params.length; i++) {
            const pName = helper.params[i];
            const argNode = expr.arguments[i];
            if (argNode) {
              const lit = extractLiteral(argNode, paramEnv);
              if (lit) {
                nextEnv.set(pName, lit);
              } else {
                nextEnv.set(pName, { kind: "expr", text: cleanText(sf, argNode) });
              }
            }
          }
          const nextStack = new Set(callStack);
          nextStack.add(fnName);
          if (ts.isBlock(helper.body)) {
            return extractStatements(helper.body.statements, prevIds, nextEnv, nextStack, new Set(localProxies), true);
          }
          return extractExprEffects(helper.body, prevIds, nextEnv, nextStack, new Set(localProxies));
        }
      }

      // Parenthesized / logical / awaited / unary
      if (ts.isParenthesizedExpression(expr)) {
        return extractExprEffects(expr.expression, prevIds, paramEnv, callStack, localProxies);
      }
      return { tails: prevIds, produced: false };
    }

    function probeExprEffects(expr, paramEnv, callStack, localProxies) {
      let found = false;
      function walk(n) {
        if (!n || found) return;
        if (ts.isCallExpression(n)) {
          const api = getArkCallName(n.expression);
          if (api && !TELEMETRY_APIS.has(api) && !QUERY_ONLY_APIS.has(api) && api !== "hasBuff") {
            found = true;
            return;
          }
          if (
            ts.isPropertyAccessExpression(n.expression) &&
            isProxyRootExpr(sf, n.expression.expression, localProxies) &&
            n.expression.name.text === "cancel"
          ) {
            found = true;
            return;
          }
          if (ts.isIdentifier(n.expression) && helpers.has(n.expression.text) && !callStack.has(n.expression.text)) {
            const h = helpers.get(n.expression.text);
            const ns = new Set(callStack);
            ns.add(n.expression.text);
            if (probeStatementOrBlock(h.body, paramEnv, ns, localProxies, true)) {
              found = true;
              return;
            }
          }
        }
        if (ts.isBinaryExpression(n) && isAssignmentOp(n.operatorToken.kind)) {
          if (ts.isPropertyAccessExpression(n.left) && isProxyRootExpr(sf, n.left.expression, localProxies)) {
            found = true;
            return;
          }
        }
        ts.forEachChild(n, walk);
      }
      walk(expr);
      return found;
    }

    function probeStatementOrBlock(node, paramEnv, callStack, localProxies, inHelper) {
      if (!node) return false;
      if (ts.isBlock(node)) {
        return node.statements.some((s) => probeStatementOrBlock(s, paramEnv, callStack, localProxies, inHelper));
      }
      if (ts.isExpressionStatement(node)) {
        return probeExprEffects(node.expression, paramEnv, callStack, localProxies);
      }
      if (ts.isVariableStatement(node)) {
        return node.declarationList.declarations.some((d) =>
          d.initializer ? probeExprEffects(d.initializer, paramEnv, callStack, localProxies) : false
        );
      }
      if (ts.isReturnStatement(node)) {
        if (!inHelper && VALUE_RETURN_EVENTS.has(eventName) && node.expression && !isUndefinedExpr(node.expression)) {
          return true;
        }
        return node.expression ? probeExprEffects(node.expression, paramEnv, callStack, localProxies) : false;
      }
      if (ts.isIfStatement(node)) {
        const cRef = collectConditionRefs(sf, node.expression, paramEnv, null);
        if (cRef.foundGeoms.length > 0) return true;
        if (probeExprEffects(node.expression, paramEnv, callStack, localProxies)) return true;
        return (
          probeStatementOrBlock(node.thenStatement, paramEnv, callStack, localProxies, inHelper) ||
          probeStatementOrBlock(node.elseStatement, paramEnv, callStack, localProxies, inHelper)
        );
      }
      if (ts.isSwitchStatement(node)) {
        return node.caseBlock.clauses.some((cl) =>
          cl.statements.some((s) => probeStatementOrBlock(s, paramEnv, callStack, localProxies, inHelper))
        );
      }
      if (ts.isForStatement(node) || ts.isForOfStatement(node) || ts.isForInStatement(node) || ts.isWhileStatement(node)) {
        return probeStatementOrBlock(node.statement, paramEnv, callStack, localProxies, inHelper);
      }
      return false;
    }

    function isEarlyExitStatement(stmt) {
      if (!stmt) return false;
      if (ts.isReturnStatement(stmt)) return !stmt.expression || isUndefinedExpr(stmt.expression);
      if (ts.isContinueStatement(stmt) || ts.isBreakStatement(stmt)) return true;
      if (ts.isBlock(stmt) && stmt.statements.length === 1) return isEarlyExitStatement(stmt.statements[0]);
      return false;
    }

    function relabelFirstEdge(srcId, tgtId, label) {
      if (!srcId || !tgtId || !label) return;
      for (let i = edges.length - 1; i >= 0; i--) {
        if (edges[i].source === srcId && edges[i].target === tgtId) {
          edges[i].label = label;
          return;
        }
      }
    }

    function extractStatement(stmt, prevIds, paramEnv, callStack, localProxies, inHelper) {
      if (!stmt) return { tails: prevIds, produced: false };

      if (ts.isBlock(stmt)) {
        return extractStatements(stmt.statements, prevIds, paramEnv, callStack, new Set(localProxies), inHelper);
      }

      if (ts.isVariableStatement(stmt)) {
        let curTails = prevIds;
        let anyProduced = false;
        let firstAdded = null;
        for (const decl of stmt.declarationList.declarations) {
          if (ts.isIdentifier(decl.name) && decl.initializer) {
            if (isProxyRootExpr(sf, decl.initializer, localProxies)) {
              localProxies.add(decl.name.text);
            }
            const res = extractExprEffects(decl.initializer, curTails, paramEnv, callStack, localProxies);
            if (res.produced) {
              anyProduced = true;
              if (!firstAdded) firstAdded = res.firstAdded;
              curTails = res.tails;
            }
          }
        }
        return { tails: curTails, produced: anyProduced, firstAdded };
      }

      if (ts.isExpressionStatement(stmt)) {
        return extractExprEffects(stmt.expression, prevIds, paramEnv, callStack, localProxies);
      }

      if (ts.isReturnStatement(stmt)) {
        if (!inHelper && VALUE_RETURN_EVENTS.has(eventName) && stmt.expression && !isUndefinedExpr(stmt.expression)) {
          const exprTxt = cleanText(sf, stmt.expression);
          const rid = mkId("ret");
          addNode({
            id: rid,
            kind: "return",
            expr: exprTxt,
            line: getLine(sf, stmt.getStart(sf)),
            label: `return ${exprTxt}`,
          });
          for (const p of prevIds) addEdge(p, rid, "exec", "");
          return { tails: [], produced: true, firstAdded: rid, terminated: true };
        }
        if (stmt.expression) {
          const res = extractExprEffects(stmt.expression, prevIds, paramEnv, callStack, localProxies);
          return { ...res, terminated: !inHelper };
        }
        return { tails: [], produced: false, terminated: !inHelper };
      }

      if (ts.isIfStatement(stmt)) {
        const evalRes = tryEvalSimpleCondition(stmt.expression, paramEnv);
        if (evalRes === true) {
          return extractStatement(stmt.thenStatement, prevIds, paramEnv, callStack, localProxies, inHelper);
        }
        if (evalRes === false) {
          return stmt.elseStatement
            ? extractStatement(stmt.elseStatement, prevIds, paramEnv, callStack, localProxies, inHelper)
            : { tails: prevIds, produced: false };
        }

        const line = getLine(sf, stmt.getStart(sf));
        const condTxt = cleanText(sf, stmt.expression);
        const condRefs = collectConditionRefs(sf, stmt.expression, paramEnv, null);

        // Early-return guard: `if (!heroUid) return;` -> concise filter condition on main flow
        if (!stmt.elseStatement && isEarlyExitStatement(stmt.thenStatement)) {
          // Skip helper-internal trivial null guards like `if (!heroUid) return null;`
          if (inHelper) {
            return { tails: prevIds, produced: false };
          }
          const cid = mkId("cond");
          addNode({
            id: cid,
            kind: "cond",
            condKind: "guard",
            expr: condTxt,
            line,
            label: `前置守卫：若 ${condTxt} 则跳过`,
          });
          for (const b of condRefs.foundBuffs) {
            buffKeys.add(b.key);
            allBuffRefs.push({ key: b.key, role: "check", event: eventName, nodeId: cid, line: b.line });
          }
          for (const p of prevIds) addEdge(p, cid, "exec", "");
          return { tails: [cid], produced: true, firstAdded: cid, nextEdgeLabel: "通过" };
        }

        // Check if condition itself is an ark.* call (like `if (ark.setProjectileLifeTime(...))`)
        if (ts.isCallExpression(stmt.expression)) {
          const api = getArkCallName(stmt.expression.expression);
          if (api && !TELEMETRY_APIS.has(api) && !QUERY_ONLY_APIS.has(api) && api !== "hasBuff") {
            const callRes = extractExprEffects(stmt.expression, prevIds, paramEnv, callStack, localProxies);
            const thenHas = probeStatementOrBlock(stmt.thenStatement, paramEnv, callStack, localProxies, inHelper);
            const elseHas = probeStatementOrBlock(stmt.elseStatement, paramEnv, callStack, localProxies, inHelper);
            if (!thenHas && !elseHas) {
              // Count skipped telemetry inside then/else
              countTelemetry(stmt.thenStatement);
              countTelemetry(stmt.elseStatement);
              return callRes;
            }
            const tRes = thenHas
              ? extractStatement(stmt.thenStatement, callRes.tails, paramEnv, callStack, new Set(localProxies), inHelper)
              : { tails: callRes.tails, produced: false };
            const eRes = elseHas
              ? extractStatement(stmt.elseStatement, callRes.tails, paramEnv, callStack, new Set(localProxies), inHelper)
              : { tails: callRes.tails, produced: false };
            return {
              tails: [...tRes.tails, ...eRes.tails],
              produced: true,
              firstAdded: callRes.firstAdded,
            };
          }
        }

        const thenHas = probeStatementOrBlock(stmt.thenStatement, paramEnv, callStack, localProxies, inHelper);
        const elseHas = probeStatementOrBlock(stmt.elseStatement, paramEnv, callStack, localProxies, inHelper);

        // If neither branch has gameplay nodes (pure telemetry/local bookkeeping), skip branch
        if (!thenHas && !elseHas && condRefs.foundGeoms.length === 0) {
          countTelemetry(stmt.thenStatement);
          countTelemetry(stmt.elseStatement);
          return { tails: prevIds, produced: false };
        }

        // If condition itself contains geometry call(s) like pointToSegmentDist <= 0.75
        let branchParents = prevIds;
        let firstAdded = null;
        if (condRefs.foundGeoms.length > 0 && !thenHas && !elseHas) {
          for (const g of condRefs.foundGeoms) {
            const gid = mkId("act");
            addNode({
              id: gid,
              kind: "action",
              api: g.api,
              apiName: g.api.replace(/^ark\./, ""),
              category: "geometry",
              args: g.args.map((a) => a.text),
              literalArgs: g.args.map((a) => (a.literalKind !== "expr" ? a.literal : null)),
              line: g.line,
              label: `${g.api}(${g.args.map((a) => a.text).join(", ")})`,
            });
            for (const p of branchParents) addEdge(p, gid, "exec", "");
            if (!firstAdded) firstAdded = gid;
            branchParents = [gid];
          }
          countTelemetry(stmt.thenStatement);
          countTelemetry(stmt.elseStatement);
          return { tails: branchParents, produced: true, firstAdded };
        }

        const cid = mkId("cond");
        const condNode = {
          id: cid,
          kind: "cond",
          condKind: "if",
          expr: condTxt,
          line,
          label: `条件：${condTxt}`,
        };
        if (condRefs.foundBuffs.length > 0) {
          condNode.checkedBuffKeys = condRefs.foundBuffs.map((b) => b.key);
        }
        addNode(condNode);
        for (const b of condRefs.foundBuffs) {
          buffKeys.add(b.key);
          allBuffRefs.push({ key: b.key, role: "check", event: eventName, nodeId: cid, line: b.line });
        }
        for (const p of prevIds) addEdge(p, cid, "exec", "");

        const outTails = [];
        if (thenHas) {
          const tRes = extractStatement(stmt.thenStatement, [cid], paramEnv, callStack, new Set(localProxies), inHelper);
          relabelFirstEdge(cid, tRes.firstAdded, "满足");
          outTails.push(...tRes.tails);
        } else {
          countTelemetry(stmt.thenStatement);
          outTails.push(cid);
        }

        if (stmt.elseStatement && elseHas) {
          const eRes = extractStatement(stmt.elseStatement, [cid], paramEnv, callStack, new Set(localProxies), inHelper);
          relabelFirstEdge(cid, eRes.firstAdded, "否则");
          outTails.push(...eRes.tails);
        } else {
          if (stmt.elseStatement) countTelemetry(stmt.elseStatement);
          // Only keep fall-through tail if then-branch didn't cover everything
          if (!outTails.includes(cid)) outTails.push(cid);
        }

        return { tails: outTails, produced: true, firstAdded: cid };
      }

      if (ts.isSwitchStatement(stmt)) {
        const hasAny = stmt.caseBlock.clauses.some((cl) =>
          cl.statements.some((s) => probeStatementOrBlock(s, paramEnv, callStack, localProxies, inHelper))
        );
        if (!hasAny) {
          countTelemetry(stmt);
          return { tails: prevIds, produced: false };
        }
        const swExpr = cleanText(sf, stmt.expression);
        const cid = mkId("cond");
        addNode({
          id: cid,
          kind: "cond",
          condKind: "switch",
          expr: swExpr,
          line: getLine(sf, stmt.getStart(sf)),
          label: `分支：switch (${swExpr})`,
        });
        for (const p of prevIds) addEdge(p, cid, "exec", "");
        const outTails = [];
        for (const cl of stmt.caseBlock.clauses) {
          const clLabel = ts.isCaseClause(cl) ? `case ${cleanText(sf, cl.expression)}` : "default";
          const res = extractStatements(cl.statements, [cid], paramEnv, callStack, new Set(localProxies), inHelper);
          if (res.produced) {
            relabelFirstEdge(cid, res.firstAdded, clLabel);
            outTails.push(...res.tails);
          }
        }
        return { tails: outTails.length ? outTails : [cid], produced: true, firstAdded: cid };
      }

      if (ts.isForStatement(stmt) || ts.isForOfStatement(stmt) || ts.isForInStatement(stmt) || ts.isWhileStatement(stmt)) {
        if (!probeStatementOrBlock(stmt.statement, paramEnv, callStack, localProxies, inHelper)) {
          countTelemetry(stmt.statement);
          return { tails: prevIds, produced: false };
        }
        let loopExpr = "loop";
        if (ts.isForStatement(stmt)) {
          loopExpr = stmt.condition ? cleanText(sf, stmt.condition) : "for";
        } else if (ts.isForOfStatement(stmt)) {
          loopExpr = `${cleanText(sf, stmt.initializer)} of ${cleanText(sf, stmt.expression)}`;
        } else if (ts.isForInStatement(stmt)) {
          loopExpr = `${cleanText(sf, stmt.initializer)} in ${cleanText(sf, stmt.expression)}`;
        } else if (ts.isWhileStatement(stmt)) {
          loopExpr = cleanText(sf, stmt.expression);
        }
        const lid = mkId("cond");
        addNode({
          id: lid,
          kind: "cond",
          condKind: "loop",
          expr: loopExpr,
          line: getLine(sf, stmt.getStart(sf)),
          label: `循环：${loopExpr}`,
        });
        for (const p of prevIds) addEdge(p, lid, "exec", "");
        const bRes = extractStatement(stmt.statement, [lid], paramEnv, callStack, new Set(localProxies), inHelper);
        relabelFirstEdge(lid, bRes.firstAdded, "每次迭代");
        return { tails: [lid], produced: true, firstAdded: lid };
      }

      return { tails: prevIds, produced: false };
    }

    function countTelemetry(node) {
      if (!node) return;
      function walk(n) {
        if (!n) return;
        if (ts.isCallExpression(n)) {
          const api = getArkCallName(n.expression);
          if (api && TELEMETRY_APIS.has(api)) telemetrySkipped += 1;
        }
        ts.forEachChild(n, walk);
      }
      walk(node);
    }

    function extractStatements(stmts, prevIds, paramEnv, callStack, localProxies, inHelper) {
      let curTails = prevIds;
      let anyProduced = false;
      let firstAdded = null;
      let pendingEdgeLabel = "";

      for (const stmt of stmts) {
        const res = extractStatement(stmt, curTails, paramEnv, callStack, localProxies, inHelper);
        if (res.produced) {
          if (pendingEdgeLabel && res.firstAdded) {
            for (const p of curTails) relabelFirstEdge(p, res.firstAdded, pendingEdgeLabel);
            pendingEdgeLabel = "";
          }
          anyProduced = true;
          if (!firstAdded) firstAdded = res.firstAdded;
          curTails = res.tails;
          if (res.nextEdgeLabel) pendingEdgeLabel = res.nextEdgeLabel;
        }
        if (res.terminated) {
          curTails = [];
          break;
        }
      }
      return { tails: curTails, produced: anyProduced, firstAdded };
    }

    if (ts.isBlock(cb.body)) {
      extractStatements(cb.body.statements, [rootId], new Map(), new Set(), proxyVars, false);
    } else {
      extractExprEffects(cb.body, [rootId], new Map(), new Set(), proxyVars);
    }

    // Collect top-level module state variables written inside this handler
    const stateWrites = new Set();
    function collectStateWrites(n) {
      if (!n) return;
      if (ts.isBinaryExpression(n) && isAssignmentOp(n.operatorToken.kind)) {
        if (ts.isIdentifier(n.left) && topLevelVars.has(n.left.text)) {
          stateWrites.add(n.left.text);
        }
      }
      ts.forEachChild(n, collectStateWrites);
    }
    collectStateWrites(cb.body);

    return {
      event: eventName,
      params,
      startLine,
      endLine,
      telemetrySkipped,
      stateWrites: Array.from(stateWrites).sort(),
      nodes,
      edges,
    };
  }

  function isAssignmentOp(kind) {
    return (
      kind === ts.SyntaxKind.EqualsToken ||
      kind === ts.SyntaxKind.PlusEqualsToken ||
      kind === ts.SyntaxKind.MinusEqualsToken ||
      kind === ts.SyntaxKind.AsteriskEqualsToken ||
      kind === ts.SyntaxKind.SlashEqualsToken
    );
  }

  findRegistrations(sf);

  const totalNodes = handlers.reduce((acc, h) => acc + h.nodes.length, 0);
  const totalEdges = handlers.reduce((acc, h) => acc + h.edges.length, 0);
  const telemetrySkipped = handlers.reduce((acc, h) => acc + h.telemetrySkipped, 0);

  return {
    ok: true,
    tsVersion: ts.version,
    helpers: Array.from(helpers.values()).map((h) => ({
      name: h.name,
      params: h.params,
      startLine: h.startLine,
      endLine: h.endLine,
    })),
    handlers,
    xrefs: {
      buffKeys: Array.from(buffKeys).sort(),
      buffRefs: allBuffRefs,
      tokenKeys: Array.from(tokenKeys).sort(),
      projectileKeys: Array.from(projectileKeys).sort(),
    },
    nonDeterministicCalls,
    summary: {
      handlerCount: handlers.length,
      helperCount: helpers.size,
      totalNodes,
      totalEdges,
      telemetrySkipped,
      eventNames: handlers.map((h) => h.event),
    },
  };
}

try {
  const src = readStdin();
  const result = extractScriptAst(src);
  process.stdout.write(JSON.stringify(result, null, 2) + "\n");
} catch (err) {
  process.stdout.write(
    JSON.stringify({ ok: false, error: String(err && err.stack ? err.stack : err) }) + "\n"
  );
  process.exit(1);
}
