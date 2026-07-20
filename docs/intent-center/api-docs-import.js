/**
 * 在 https://aitocustomer.cn/api-docs.html 打开浏览器控制台，粘贴并执行本脚本，
 * 将「内容生产」接口合并进当前文档（localStorage）。
 *
 * 若页面使用的 storage key 不同，可在控制台执行：
 *   Object.keys(localStorage).filter(k => k.includes('api'))
 */
(async () => {
  const resp = await fetch('/docs/intent-center/api-docs-content-generate.json');
  if (!resp.ok) {
    console.error('无法加载 JSON，请先把 api-docs-content-generate.json 部署到同域，或手动复制 JSON 内容');
    return;
  }
  const incoming = await resp.json();
  const STORAGE_KEYS = [
    'intent_api_docs_v1',
    'intent-center-api-docs',
    'api_docs_v1',
    'openclaw_api_docs',
  ];
  let storeKey = STORAGE_KEYS.find((k) => localStorage.getItem(k));
  if (!storeKey) {
    storeKey = 'intent_api_docs_v1';
  }
  let current = {};
  try {
    current = JSON.parse(localStorage.getItem(storeKey) || '{}');
  } catch (_) {
    current = {};
  }
  if (!Array.isArray(current.categories)) current.categories = [];
  if (!Array.isArray(current.apis)) current.apis = [];
  if (incoming.baseUrl) current.baseUrl = incoming.baseUrl;
  for (const cat of incoming.categories || []) {
    const idx = current.categories.findIndex((c) => c.id === cat.id);
    if (idx >= 0) current.categories[idx] = { ...current.categories[idx], ...cat };
    else current.categories.push(cat);
  }
  for (const api of incoming.apis || []) {
    const idx = current.apis.findIndex((a) => a.id === api.id);
    if (idx >= 0) current.apis[idx] = { ...current.apis[idx], ...api };
    else current.apis.push(api);
  }
  current.updatedAt = incoming.updatedAt || new Date().toISOString();
  localStorage.setItem(storeKey, JSON.stringify(current));
  console.log(`已写入 ${storeKey}：+${(incoming.apis || []).length} 个接口`);
  location.reload();
})();
