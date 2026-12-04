// Multi-model Gemini Web + GitHub code-import workflow runner for ego-browser.
const fs = await import("node:fs/promises");
const path = await import("node:path");

const cfgPath = globalThis.__GEMINI_WF_CONFIG_PATH;
if (!cfgPath) throw new Error("Missing globalThis.__GEMINI_WF_CONFIG_PATH");
const cfg = JSON.parse(await fs.readFile(cfgPath, "utf8"));
const DEFAULT_HIGHEST_THINKING = "高(?:\\s|[（(])*詳盡|最高|Max|Deep\\s*Think|High\\s*\\(?detailed\\)?|\\bHigh\\b|^高$";

const pickMenuItem = async (page, patternStr, flags = "i") => {
  const rx = new RegExp(patternStr, flags);
  return await page.evaluate(({ src, fl }) => {
    const r = new RegExp(src, fl);
    const els = [...document.querySelectorAll('.cdk-overlay-pane [role="menuitemradio"], .cdk-overlay-pane [role="menuitem"], .cdk-overlay-pane [role="option"], [role="dialog"] button, dialog button, main button')];
    const hit = els.find((el) => {
      if (el.disabled || el.getAttribute("aria-disabled") === "true") return false;
      const vis = !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
      const txt = `${el.innerText || ""} ${el.getAttribute("aria-label") || ""}`.trim().replace(/\s+/g, " ");
      return vis && r.test(txt);
    });
    if (!hit) return null;
    hit.click();
    return (hit.innerText || hit.getAttribute("aria-label") || "").trim().replace(/\s+/g, " ");
  }, { src: rx.source, fl: rx.flags });
};

const closeOverlays = async (page) => {
  for (let i = 0; i < 4; i++) {
    const open = await page.evaluate(() =>
      [...document.querySelectorAll('.cdk-overlay-backdrop, [role="dialog"], dialog, [role="menu"]')]
        .some((el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length))
    );
    if (!open) break;
    await page.keyboard.press("Escape").catch(() => {});
    await page.waitForTimeout(350);
  }
};

const ensurePickerOpen = async (page, label) => {
  const open = await page.evaluate(() => [...document.querySelectorAll('[role="menuitemradio"]')].some((e) => !!(e.offsetWidth || e.offsetHeight)));
  if (!open) {
    await page.click('loc=css:button[aria-label*="模式挑選器"]', { label });
    await page.waitForTimeout(600);
  }
};

const listModeItems = async (page) => {
  await page.click('loc=css:button[aria-label*="開啟模式挑選器"]', { label: "open Gemini model picker" });
  await page.waitForTimeout(500);
  const items = await page.evaluate(() =>
    [...document.querySelectorAll('[role="menuitemradio"], [role="menuitem"]')].map((el) => ({
      role: el.getAttribute("role"),
      text: (el.innerText || "").trim().replace(/\s+/g, " "),
      selected: el.getAttribute("aria-checked") || el.getAttribute("aria-selected"),
    })).filter((x) => x.text)
  );
  await page.keyboard.press("Escape").catch(() => {});
  return items;
};

const findAndPickOverlayItem = async (page, patternStr, skipIfChecked = true) => {
  const rx = new RegExp(patternStr, "i");
  return await page.evaluate(({ src, fl, skip }) => {
    const r = new RegExp(src, fl);
    const els = [...document.querySelectorAll('.cdk-overlay-pane [role="menuitemradio"], .cdk-overlay-pane [role="menuitem"], .cdk-overlay-pane [role="option"]')];
    const hit = els.find((el) => {
      if (el.disabled || el.getAttribute("aria-disabled") === "true") return false;
      const vis = !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
      const txt = `${el.innerText || ""} ${el.getAttribute("aria-label") || ""}`.trim().replace(/\s+/g, " ");
      return vis && r.test(txt);
    });
    if (!hit) return null;
    const label = (hit.innerText || hit.getAttribute("aria-label") || "").trim().replace(/\s+/g, " ");
    const checked = hit.getAttribute("aria-checked") === "true" || hit.getAttribute("aria-selected") === "true";
    if (skip && checked) return { label, status: "ALREADY_HIGHEST" };
    hit.click();
    return { label, status: "SELECTED" };
  }, { src: rx.source, fl: rx.flags, skip: skipIfChecked });
};

const pickHighestThinking = async (page, patternStr, laneId) => {
  await ensurePickerOpen(page, `reopen picker for thinking ${laneId}`);
  await page.waitForTimeout(200);
  let hit = await findAndPickOverlayItem(page, patternStr, true);
  if (hit) return { pickedThinking: hit.label, thinkingStatus: hit.status };

  // Fallback 1: look for a thinking/reasoning submenu item in overlay or standalone composer control.
  const subOpened = await page.evaluate(() => {
    const triggers = [
      ...document.querySelectorAll('.cdk-overlay-pane [role="menuitem"], .cdk-overlay-pane button, button[aria-label*="思考"], button[aria-label*="推理"], button[aria-label*="Thinking"], button[aria-label*="Reasoning"]'),
    ];
    const rx = /思考程度|思考等級|推理等級|Thinking|Reasoning/i;
    const tr = triggers.find((el) => {
      if (el.disabled || el.getAttribute("aria-disabled") === "true") return false;
      const vis = !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
      const txt = `${el.innerText || ""} ${el.getAttribute("aria-label") || ""}`.trim();
      return vis && rx.test(txt);
    });
    if (!tr) return false;
    tr.click();
    return true;
  });
  if (subOpened) {
    await page.waitForTimeout(400);
    hit = await findAndPickOverlayItem(page, patternStr, true);
    if (hit) return { pickedThinking: hit.label, thinkingStatus: hit.status };
  }

  // Fallback 2: rank visible reasoning/thinking radio items in .cdk-overlay-pane by tier.
  const best = await page.evaluate(() => {
    const els = [...document.querySelectorAll('.cdk-overlay-pane [role="menuitemradio"], .cdk-overlay-pane [role="menuitem"], .cdk-overlay-pane [role="option"]')]
      .filter((el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length));
    let inThinkingSection = false;
    const tierScore = (txt) => {
      if (/最高|\bMax\b|Deep\s*Think/i.test(txt)) return 4;
      if (/高.*詳盡|^高(?:\s|$)|\bHigh\b/i.test(txt)) return 3;
      if (/中等|適中|\bMedium\b/i.test(txt)) return 2;
      if (/^低(?:\s|$)|快速|\bLow\b/i.test(txt)) return 1;
      return 0;
    };
    const isModelTxt = (txt) => /Hydrogen|Neon|Carbon|^自動\b/i.test(txt);
    const candidates = [];
    els.forEach((el, idx) => {
      const txt = `${el.innerText || ""} ${el.getAttribute("aria-label") || ""}`.trim().replace(/\s+/g, " ");
      const role = el.getAttribute("role");
      if (role === "menuitem" && /思考|推理|Thinking|Reasoning/i.test(txt)) {
        inThinkingSection = true;
        return;
      }
      if (el.disabled || el.getAttribute("aria-disabled") === "true" || isModelTxt(txt)) return;
      const score = tierScore(txt);
      if (inThinkingSection || score > 0) {
        candidates.push({ el, txt, score, idx });
      }
    });
    if (!candidates.length) return null;
    candidates.sort((a, b) => (b.score - a.score) || (b.idx - a.idx));
    const top = candidates[0];
    const checked = top.el.getAttribute("aria-checked") === "true" || top.el.getAttribute("aria-selected") === "true";
    if (!checked) top.el.click();
    return { label: top.txt, status: checked ? "ALREADY_HIGHEST" : "SELECTED" };
  });
  if (best) return { pickedThinking: best.label, thinkingStatus: best.status };
  return { pickedThinking: null, thinkingStatus: "NOT_EXPOSED_IN_UI" };
};

const selectModelAndThinking = async (page, lane) => {
  const thinkingPattern = lane.thinkingMatch === false
    ? null
    : (lane.thinkingMatch || cfg.defaultThinkingMatch || DEFAULT_HIGHEST_THINKING);
  let pre = { pickedThinking: null, thinkingStatus: lane.thinkingMatch === false ? "OPTED_OUT" : "NOT_EXPOSED_IN_UI" };
  if (lane.useTaskMode && thinkingPattern) {
    pre = await pickHighestThinking(page, thinkingPattern, `${lane.id}_pre_task`);
    await closeOverlays(page);
    await page.waitForTimeout(300);
  }
  if (lane.useTaskMode) {
    const taskBtn = await pickMenuItem(page, "^(?:任務|Task)$");
    await page.waitForTimeout(500);
    if (!taskBtn) console.log(`[${lane.id}] task_mode_button_not_found`);
  }
  await ensurePickerOpen(page, `open model picker for ${lane.id}`);
  const pickedModel = lane.modelMatch ? await pickMenuItem(page, lane.modelMatch) : null;
  await page.waitForTimeout(700);
  let pickedThinking = null;
  let thinkingStatus = lane.thinkingMatch === false ? "OPTED_OUT" : "NOT_EXPOSED_IN_UI";
  if (thinkingPattern) {
    const res = await pickHighestThinking(page, thinkingPattern, lane.id);
    if (res.pickedThinking) {
      pickedThinking = res.pickedThinking;
      thinkingStatus = res.thinkingStatus;
    } else if (lane.useTaskMode && pre.pickedThinking) {
      pickedThinking = pre.pickedThinking;
      thinkingStatus = "PRESET_IN_CHAT_THEN_TASK_LOCKED";
    }
    console.log(`[${lane.id}] thinking=${pickedThinking || thinkingStatus} status=${thinkingStatus}`);
  }
  await closeOverlays(page);
  return { pickedModel, pickedThinking, thinkingStatus };
};

const tryAttachGithubRepo = async (page, repoUrl, laneId) => {
  await closeOverlays(page);
  await page.click('loc=css:button[aria-label="上傳與工具"]', { label: `open upload menu for ${laneId}` });
  await page.waitForTimeout(700);
  let ghItem = await pickMenuItem(page, "匯入程式碼|Import code|GitHub");
  if (!ghItem) {
    const moreItem = await pickMenuItem(page, "更多上傳|More upload");
    if (moreItem) {
      await page.waitForTimeout(500);
      ghItem = await pickMenuItem(page, "匯入程式碼|Import code|GitHub");
    }
  }
  if (!ghItem) {
    const visibleItems = await page.evaluate(() =>
      [...document.querySelectorAll('[role="menuitem"], [role="option"]')].map((e) => (e.innerText || "").trim()).filter(Boolean)
    );
    await page.keyboard.press("Escape").catch(() => {});
    return { ok: false, status: "GITHUB_MENU_NOT_FOUND", visibleItems };
  }
  let dialogState = { hasInput: false, dialogText: "", buttons: [] };
  for (let w = 0; w < 12; w++) {
    await page.waitForTimeout(400);
    dialogState = await page.evaluate(() => {
      const inputs = [...document.querySelectorAll('dialog input, [role="dialog"] input, input[type="url"], input[type="text"]')]
        .filter((el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length));
      const btns = [...document.querySelectorAll('dialog button, [role="dialog"] button, button')]
        .filter((el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length))
        .map((el) => (el.innerText || el.getAttribute("aria-label") || "").trim())
        .filter(Boolean);
      const dialogText = ([...document.querySelectorAll('[role="dialog"], dialog')].map((d) => d.innerText || "").join("\n")).slice(0, 600);
      return { hasInput: inputs.length > 0, dialogText, buttons: btns.slice(-15) };
    });
    if (dialogState.hasInput || (w >= 2 && dialogState.dialogText.length > 0)) break;
  }
  if (!dialogState.hasInput) {
    const needsAuth = /GitHub|登入|授權|連結|Connect|Sign in|Authorize/i.test(dialogState.dialogText);
    await page.keyboard.press("Escape").catch(() => {});
    return { ok: false, status: needsAuth ? "NEEDS_OAUTH" : "IMPORT_DIALOG_NO_INPUT", dialogText: dialogState.dialogText };
  }
  await page.evaluate(() => {
    for (const el of document.querySelectorAll('[data-wf-gh-input]')) el.removeAttribute('data-wf-gh-input');
    const hit = [...document.querySelectorAll('dialog input, [role="dialog"] input, input[type="url"], input[type="text"]')]
      .find((el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length));
    if (hit) hit.setAttribute('data-wf-gh-input', '1');
  });
  await page.fill('loc=css:[data-wf-gh-input="1"]', repoUrl);
  await page.waitForTimeout(400);
  const imported = await pickMenuItem(page, "^(?:匯入|Import|連結|Add|新增)$");
  if (!imported) {
    await closeOverlays(page);
    return { ok: false, status: "IMPORT_BUTTON_NOT_FOUND", menuItem: ghItem };
  }
  let postState = { stillOpen: true, detail: "" };
  for (let k = 0; k < 24; k++) {
    await page.waitForTimeout(500);
    postState = await page.evaluate(() => {
      const dialogs = [...document.querySelectorAll('[role="dialog"], dialog')].filter((d) => !!(d.offsetWidth || d.offsetHeight));
      return { stillOpen: dialogs.length > 0, detail: dialogs.map((d) => d.innerText || "").join("\n").slice(0, 500) };
    });
    if (!postState.stillOpen || /error|unable|private|oauth|sign in|失敗|無法|授權|權限/i.test(postState.detail)) break;
  }
  if (postState.stillOpen || /error|unable|private|oauth|sign in|失敗|無法|授權|權限/i.test(postState.detail)) {
    await closeOverlays(page);
    return { ok: false, status: "IMPORT_FAILED_OR_NEEDS_AUTH", detail: postState.detail, imported };
  }
  await closeOverlays(page);
  return { ok: true, status: "GITHUB_IMPORTED", menuItem: ghItem, imported };
};

const attachFallbackFiles = async (page, files, laneId) => {
  await closeOverlays(page);
  await page.click('loc=css:button[aria-label="上傳與工具"]', { label: `open upload menu fallback ${laneId}` });
  await page.waitForSelector('loc=role:menuitem[name="上傳檔案. 文件、資料、程式碼檔案"]', { state: "visible", timeout: 10000 });
  const chooserPromise = page.waitForFileChooser({ timeout: 10000 });
  await page.click('loc=role:menuitem[name="上傳檔案. 文件、資料、程式碼檔案"]', { label: `upload fallback files ${laneId}` });
  const chooser = await chooserPromise;
  await chooser.setFiles(files);
  await page.waitForTimeout(3000);
  return { ok: true, status: "FALLBACK_FILES_ATTACHED", count: files.length };
};

const pollPage = async (page) => await page.evaluate(() => {
  const bodyText = (document.body?.innerText || "").slice(0, 1500);
  const hasCaptcha = /verify you are human|captcha|recaptcha|turnstile/i.test(bodyText);
  const stopVisible = [...document.querySelectorAll('button[aria-label*="停止"], button[aria-label*="Stop"]')]
    .some((b) => !b.disabled && !!(b.offsetWidth || b.offsetHeight || b.getClientRects().length));
  const userTurns = [...document.querySelectorAll("user-query")].length;
  const msgTexts = [...document.querySelectorAll("model-response message-content")]
    .map((e) => (e.innerText || "").trim()).filter(Boolean);
  const mdTexts = (!stopVisible && !msgTexts.length) ? [...document.querySelectorAll("model-response .markdown, message-content")]
    .map((e) => (e.innerText || "").trim()).filter(Boolean) : [];
  const respTexts = (!stopVisible && !msgTexts.length && !mdTexts.length) ? [...document.querySelectorAll("model-response")]
    .map((e) => (e.innerText || "").trim()).filter(Boolean) : [];
  const picked = msgTexts.length ? msgTexts : (mdTexts.length ? mdTexts : respTexts);
  return {
    url: location.href, title: document.title, hasCaptcha, stopVisible, userTurns,
    hasFinalMsg: (msgTexts.at(-1) || mdTexts.at(-1) || "").length > 0, hasAnyResp: (picked.at(-1) || "").length > 0,
    content: picked.join("\n\n---\n\n"),
  };
});

const task = await taskSpace(cfg.spaceName || "Gemini Web GitHub Workflow");
const laneStates = [];
for (let i = 0; i < cfg.lanes.length; i++) {
  const lane = cfg.lanes[i];
  const page = i === 0 ? task.page("p1") : await task.newPage();
  await page.goto("https://gemini.google.com/app", { waitUntil: "domcontentloaded", timeout: 30000 });
  await page.waitForSelector('loc=css:button[aria-label*="開啟模式挑選器"]', { state: "visible", timeout: 20000 });
  await page.waitForTimeout(1000);
  if (cfg.listModelsOnly) {
    const models = await listModeItems(page);
    await page.click('loc=css:button[aria-label="上傳與工具"]', { label: "open upload menu inspect" });
    await page.waitForTimeout(600);
    const readMenu = async () => await page.evaluate(() =>
      [...document.querySelectorAll('[role="menuitem"], [role="option"]')].map((el) => (el.innerText || "").trim().replace(/\s+/g, " ")).filter(Boolean)
    );
    const uploadMenu = await readMenu();
    let uploadSubmenu = [];
    const moreItem = await pickMenuItem(page, "更多上傳|More upload");
    if (moreItem) {
      await page.waitForTimeout(500);
      uploadSubmenu = await readMenu();
    }
    await page.keyboard.press("Escape").catch(() => {});
    console.log("AVAILABLE_GEMINI_MODELS:", JSON.stringify(models));
    console.log("AVAILABLE_UPLOAD_MENU:", JSON.stringify({ uploadMenu, uploadSubmenu }));
    await task.finish({ keep: [] });
    break;
  } else {
    const mode = await selectModelAndThinking(page, lane);
    let attach = { ok: false, status: "SKIPPED" };
    if (cfg.repoUrl) attach = await tryAttachGithubRepo(page, cfg.repoUrl, lane.id);
    const extraList = [...(Array.isArray(cfg.fallbackFiles) ? cfg.fallbackFiles : []), ...(Array.isArray(cfg.extraFiles) ? cfg.extraFiles : [])];
    if ((!attach.ok || cfg.alwaysAttachFiles || Array.isArray(cfg.extraFiles)) && extraList.length > 0 && cfg.allowFallback !== false) {
      attach = { ...(await attachFallbackFiles(page, extraList, lane.id)), githubSync: attach };
    }
    const beforeTurns = await page.evaluate(() => document.querySelectorAll("user-query").length);
    await page.click('loc=role:textbox[name="請輸入 Gemini 提示詞"]', { label: `focus prompt box ${lane.id}` });
    await page.keyboard.paste(lane.prompt);
    await page.waitForTimeout(800);
    await page.click('loc=css:button[aria-label="傳送訊息"]', { label: `submit ${lane.id}` });
    await page.waitForTimeout(2500);
    const afterTurns = await page.evaluate(() => document.querySelectorAll("user-query").length);
    if (afterTurns <= beforeTurns) throw new Error(`SUBMIT_NOT_CONFIRMED:${lane.id}`);
    const url = await page.url();
    laneStates.push({ lane, page, mode, attach, url, done: false, result: null });
  }
}

if (!cfg.listModelsOnly) {
  const start = Date.now(), maxMs = Number(cfg.timeoutMs || 360000);
  while (Date.now() - start < maxMs && laneStates.some((s) => !s.done)) {
    for (const st of laneStates) {
      if (st.done) continue;
      try {
        const snap = await pollPage(st.page);
        if (snap.hasCaptcha) {
          await task.handOff();
          throw new Error(`CAPTCHA_DETECTED:${st.lane.id}`);
        }
        if (snap.url && snap.url.includes("/app/") && st.url === "https://gemini.google.com/app") st.url = snap.url;
        const minChars = st.lane.useTaskMode ? 200 : 1;
        if (!snap.stopVisible && (snap.hasFinalMsg || snap.hasAnyResp) && snap.userTurns > 0 && (snap.content || "").trim().length >= minChars) {
          await st.page.waitForTimeout(5000);
          const snap2 = await pollPage(st.page);
          if (!snap2.stopVisible && (snap2.hasFinalMsg || snap2.hasAnyResp) && (snap2.content || "").trim().length >= minChars && snap2.content === snap.content) {
            st.result = snap2;
            st.done = true;
          }
        }
      } catch (err) {
        if (String(err?.message || "").startsWith("CAPTCHA_DETECTED")) throw err;
        console.log(`POLL_RECOVER_${st.lane.id}:`, String(err?.message || err));
        if (st.url && st.url.includes("/app/")) {
          await st.page.close().catch(() => {});
          st.page = await task.newPage();
          await st.page.goto(st.url, { waitUntil: "domcontentloaded", timeout: 30000 });
          await st.page.waitForTimeout(3500);
        }
      }
    }
    if (laneStates.every((s) => s.done)) break;
    const waitPage = (laneStates.find((s) => !s.done && s.page) || laneStates[0]).page;
    await waitPage.waitForTimeout(5000);
  }

  const summary = [];
  await fs.mkdir(cfg.outDir, { recursive: true });
  for (const st of laneStates) {
    const outPath = path.join(cfg.outDir, st.lane.outputFile || `gemini_${cfg.roundTag || "run"}_${st.lane.id}.md`);
    const body = `# Gemini Web ${cfg.roundTag || ""} (${st.lane.id})\n- Mode: ${JSON.stringify(st.mode)}\n- Sync: ${JSON.stringify(st.attach)}\n- URL: ${st.result?.url || st.url}\n- Done: ${st.done}\n\n${st.result?.content || ""}\n`;
    await fs.writeFile(outPath, body, "utf8");
    summary.push({ id: st.lane.id, done: st.done, url: st.result?.url || st.url, mode: st.mode, attach: st.attach, outPath, chars: body.length });
  }
  await task.finish({ keep: cfg.keepTabs ? laneStates.map((s) => s.page.label) : [] });
  console.log("WORKFLOW_SUMMARY=" + JSON.stringify({ spaceId: task.spaceId, elapsedMs: Date.now() - start, lanes: summary }));
  if (laneStates.some((s) => !s.done)) process.exitCode = 1;
}
