(function () {
  "use strict";

  var state = {
    status: null,
    products: [],
    rules: [],
    deliveryRules: [],
    deliveryLogs: [],
    conversations: [],
    selectedConversation: null,
    editingRule: null
  };

  var pageMeta = {
    dashboard: ["控制台", "查看机器人状态和今日运行情况"],
    inbox: ["消息中心", "查看会话、处理转人工消息"],
    products: ["商品资料", "维护机器人可以引用的确定信息"],
    rules: ["回复规则", "配置关键词、优先级和处理方式"],
    delivery: ["自动交付", "确认付款后发送网盘链接并记录交付结果"],
    logs: ["风险与日志", "检查人工接管、失败与自动操作"],
    settings: ["连接设置", "安全配置真实闲鱼账号"]
  };

  function el(id) { return document.getElementById(id); }
  function esc(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }
  function formatTime(value) {
    if (!value) return "";
    var date = new Date(value);
    if (Number.isNaN(date.getTime())) return String(value);
    return date.toLocaleString("zh-CN", {hour12: false, timeZone: "Asia/Shanghai"});
  }
  function boolFromForm(value) {
    if (value === "true") return true;
    if (value === "false") return false;
    return null;
  }
  function toast(message, isError) {
    var node = el("toast");
    node.textContent = message;
    node.className = "toast show" + (isError ? " error" : "");
    window.clearTimeout(toast.timer);
    toast.timer = window.setTimeout(function () { node.className = "toast"; }, 2600);
  }
  async function api(path, options) {
    var config = options || {};
    config.headers = Object.assign({"Content-Type": "application/json"}, config.headers || {});
    var response = await fetch(path, config);
    var payload = null;
    try { payload = await response.json(); } catch (error) { payload = null; }
    if (!response.ok) {
      throw new Error(payload && payload.detail ? payload.detail : "请求失败（" + response.status + "）");
    }
    return payload;
  }

  function showPage(name) {
    document.querySelectorAll(".nav").forEach(function (node) {
      node.classList.toggle("active", node.dataset.page === name);
    });
    document.querySelectorAll(".page").forEach(function (node) {
      node.classList.toggle("active", node.id === "page-" + name);
    });
    el("pageTitle").textContent = pageMeta[name][0];
    el("pageSubtitle").textContent = pageMeta[name][1];
    if (name === "inbox") loadConversations();
    if (name === "products") loadProducts();
    if (name === "rules") loadRules();
    if (name === "delivery") loadDelivery();
    if (name === "logs") loadLogs();
  }

  async function loadStatus() {
    try {
      state.status = await api("/api/status");
      var runtime = state.status.runtime;
      var connector = runtime.connector;
      var dashboard = state.status.dashboard;
      el("autoReplyToggle").checked = runtime.auto_reply_enabled;
      el("autoDeliveryToggle").checked = runtime.auto_delivery_enabled;
      el("metricConversations").textContent = dashboard.conversations;
      el("metricAttention").textContent = dashboard.needs_attention;
      el("metricPending").textContent = dashboard.pending_sends;
      el("metricSent").textContent = dashboard.sent_today;
      el("statusMode").textContent = connector.type || "-";
      el("statusOnline").textContent = connector.online ? "在线" : "离线";
      el("statusFailures").textContent = runtime.failure_streak;
      el("statusSafety").textContent = runtime.auto_reply_enabled ? "自动回复开启" : "安全停机";
      el("connectionText").textContent = connector.online ? "消息连接在线" : "消息连接离线";
      el("connectorType").textContent = "模式：" + (connector.type || "-");
      el("connectionDot").classList.toggle("online", Boolean(connector.online));
      el("debugPanel").classList.toggle("hidden", connector.type !== "mock");
      el("debugDeliveryPanel").classList.toggle("hidden", connector.type !== "mock");
      var badge = el("attentionBadge");
      badge.textContent = dashboard.needs_attention;
      badge.classList.toggle("hidden", dashboard.needs_attention === 0);
    } catch (error) {
      el("connectionText").textContent = "服务连接失败";
      el("connectionDot").classList.remove("online");
    }
  }

  async function toggleAutoReply() {
    var checkbox = el("autoReplyToggle");
    var desired = checkbox.checked;
    try {
      await api("/api/settings/auto-reply", {
        method: "PUT",
        body: JSON.stringify({enabled: desired})
      });
      toast(desired ? "自动回复已开启" : "自动回复已关闭");
      await loadStatus();
    } catch (error) {
      checkbox.checked = !desired;
      toast(error.message, true);
    }
  }

  async function toggleAutoDelivery() {
    var checkbox = el("autoDeliveryToggle");
    var desired = checkbox.checked;
    try {
      await api("/api/settings/auto-delivery", {
        method: "PUT",
        body: JSON.stringify({enabled: desired})
      });
      toast(desired ? "自动交付已开启" : "自动交付已关闭");
      await loadStatus();
    } catch (error) {
      checkbox.checked = !desired;
      toast(error.message, true);
    }
  }

  async function injectDebug(event) {
    event.preventDefault();
    try {
      await api("/api/debug/inject", {
        method: "POST",
        body: JSON.stringify({
          text: el("debugText").value,
          item_id: el("debugItemId").value || null,
          conversation_id: "demo-conversation",
          sender_id: "demo-buyer",
          sender_name: "测试买家"
        })
      });
      toast("测试消息已注入");
      window.setTimeout(loadStatus, 700);
    } catch (error) { toast(error.message, true); }
  }

  async function loadProducts() {
    try {
      state.products = await api("/api/products");
      renderProducts();
    } catch (error) { toast(error.message, true); }
  }
  function renderProducts() {
    var rows = state.products.map(function (product) {
      var status = product.active == null ? "未知" : product.active ? "在售" : "下架";
      var shipping = product.free_shipping == null ? "未知" : product.free_shipping ? "包邮" : "不包邮";
      return "<tr><td><strong>" + esc(product.title || "未命名商品") + "</strong><br><small>" + esc(product.item_id) +
        "</small></td><td>" + (product.price == null ? "-" : "￥" + esc(product.price)) +
        "</td><td>" + esc(status) + "</td><td>" + esc(shipping) +
        "</td><td class='row-actions'><button data-product-edit='" + esc(product.item_id) +
        "'>编辑</button><button class='delete' data-product-delete='" + esc(product.item_id) + "'>删除</button></td></tr>";
    }).join("");
    el("productRows").innerHTML = rows || "<tr><td colspan='5' class='empty'>尚未配置商品</td></tr>";
  }
  function resetProductForm() { el("productForm").reset(); }
  function editProduct(itemId) {
    var product = state.products.find(function (item) { return item.item_id === itemId; });
    if (!product) return;
    var form = el("productForm");
    Object.keys(product).forEach(function (key) {
      if (!form.elements[key]) return;
      var value = product[key];
      if (["active", "free_shipping", "supports_pickup"].indexOf(key) >= 0) {
        form.elements[key].value = value == null ? "" : String(Boolean(value));
      } else {
        form.elements[key].value = value == null ? "" : value;
      }
    });
  }
  async function saveProduct(event) {
    event.preventDefault();
    var form = new FormData(event.target);
    var rawPrice = form.get("price");
    var payload = {
      item_id: String(form.get("item_id") || "").trim(),
      title: String(form.get("title") || "").trim(),
      price: rawPrice === "" ? null : Number(rawPrice),
      active: boolFromForm(form.get("active")),
      free_shipping: boolFromForm(form.get("free_shipping")),
      supports_pickup: boolFromForm(form.get("supports_pickup")),
      dispatch_time: String(form.get("dispatch_time") || "").trim(),
      condition_note: String(form.get("condition_note") || "").trim(),
      repair_note: String(form.get("repair_note") || "").trim(),
      stock_note: String(form.get("stock_note") || "").trim(),
      custom_fields: {}
    };
    try {
      await api("/api/products", {method: "POST", body: JSON.stringify(payload)});
      toast("商品资料已保存");
      resetProductForm();
      await loadProducts();
    } catch (error) { toast(error.message, true); }
  }
  async function deleteProduct(itemId) {
    if (!window.confirm("确定删除商品 “" + itemId + "” 的资料吗？")) return;
    try {
      await api("/api/products/" + encodeURIComponent(itemId), {method: "DELETE"});
      toast("商品资料已删除");
      await loadProducts();
    } catch (error) { toast(error.message, true); }
  }

  async function loadDelivery() {
    try {
      var result = await Promise.all([api("/api/delivery-rules"), api("/api/delivery-logs")]);
      state.deliveryRules = result[0];
      state.deliveryLogs = result[1];
      renderDeliveryRules();
      renderDeliveryLogs();
    } catch (error) { toast(error.message, true); }
  }
  function renderDeliveryRules() {
    var rows = state.deliveryRules.map(function (rule) {
      var preview = rule.delivery_text.length > 32 ? rule.delivery_text.slice(0, 32) + "…" : rule.delivery_text;
      return "<tr><td><strong>" + esc(rule.item_id) + "</strong></td><td>" + esc(preview) +
        "</td><td><span class='pill " + (rule.enabled ? "on" : "") + "'>" +
        (rule.enabled ? "启用" : "停用") + "</span></td><td class='row-actions'><button data-delivery-edit='" +
        esc(rule.item_id) + "'>编辑</button><button class='delete' data-delivery-delete='" + esc(rule.item_id) +
        "'>删除</button></td></tr>";
    }).join("");
    el("deliveryRuleRows").innerHTML = rows || "<tr><td colspan='4' class='empty'>尚未配置交付规则</td></tr>";
  }
  function renderDeliveryLogs() {
    var statusLabels = {pending: "等待发送", sent: "已发送", failed: "失败", cancelled: "已取消"};
    var rows = state.deliveryLogs.map(function (log) {
      return "<tr><td>" + esc(formatTime(log.created_at)) + "</td><td>" + esc(log.order_id) +
        "</td><td>" + esc(log.item_id) + "</td><td>" + esc(statusLabels[log.status] || log.status) +
        "</td><td>" + esc(log.detail || "-") + "</td></tr>";
    }).join("");
    el("deliveryLogRows").innerHTML = rows || "<tr><td colspan='5' class='empty'>暂无交付记录</td></tr>";
  }
  function resetDeliveryForm() { el("deliveryForm").reset(); }
  function editDeliveryRule(itemId) {
    var rule = state.deliveryRules.find(function (item) { return item.item_id === itemId; });
    if (!rule) return;
    var form = el("deliveryForm");
    form.elements.item_id.value = rule.item_id;
    form.elements.delivery_text.value = rule.delivery_text;
    form.elements.enabled.checked = rule.enabled;
  }
  async function saveDeliveryRule(event) {
    event.preventDefault();
    var form = new FormData(event.target);
    var payload = {
      item_id: String(form.get("item_id") || "").trim(),
      delivery_text: String(form.get("delivery_text") || "").trim(),
      enabled: form.get("enabled") === "on"
    };
    try {
      await api("/api/delivery-rules", {method: "POST", body: JSON.stringify(payload)});
      toast("交付规则已保存");
      resetDeliveryForm();
      await loadDelivery();
    } catch (error) { toast(error.message, true); }
  }
  async function deleteDeliveryRule(itemId) {
    if (!window.confirm("确定删除商品 “" + itemId + "” 的交付规则吗？")) return;
    try {
      await api("/api/delivery-rules/" + encodeURIComponent(itemId), {method: "DELETE"});
      toast("交付规则已删除");
      await loadDelivery();
    } catch (error) { toast(error.message, true); }
  }
  async function injectPaidOrder(event) {
    event.preventDefault();
    try {
      await api("/api/debug/paid-order", {
        method: "POST",
        body: JSON.stringify({
          order_id: el("debugPaidOrderId").value.trim(),
          item_id: el("debugPaidItemId").value.trim(),
          conversation_id: "demo-delivery-conversation",
          buyer_id: "demo-delivery-buyer"
        })
      });
      toast("模拟付款事件已注入");
      window.setTimeout(loadDelivery, 700);
    } catch (error) { toast(error.message, true); }
  }

  async function loadRules() {
    try {
      state.rules = await api("/api/rules");
      renderRules();
    } catch (error) { toast(error.message, true); }
  }
  function renderRules() {
    var matchLabels = {
      exact_any: "完全等于", contains_any: "包含任一", contains_all: "包含全部",
      starts_with_any: "开头匹配", regex: "正则"
    };
    var actionLabels = {reply: "自动回复", manual: "转人工", ignore: "忽略"};
    var rows = state.rules.map(function (rule) {
      return "<tr><td>" + esc(rule.priority) + "</td><td><strong>" + esc(rule.name) +
        "</strong><br><small>" + esc(rule.patterns.join("、")) + "</small></td><td>" +
        esc(matchLabels[rule.match_type] || rule.match_type) + "</td><td>" +
        esc(actionLabels[rule.action] || rule.action) + "</td><td><span class='pill " +
        (rule.enabled ? "on" : "") + "'>" + (rule.enabled ? "启用" : "停用") +
        "</span></td><td class='row-actions'><button data-rule-toggle='" + rule.id + "'>" +
        (rule.enabled ? "停用" : "启用") + "</button><button data-rule-edit='" + rule.id +
        "'>编辑</button><button class='delete' data-rule-delete='" + rule.id + "'>删除</button></td></tr>";
    }).join("");
    el("ruleRows").innerHTML = rows || "<tr><td colspan='6' class='empty'>暂无规则</td></tr>";
  }
  function openRuleEditor(rule) {
    state.editingRule = rule || null;
    var form = el("ruleForm");
    form.reset();
    el("ruleEditor").classList.remove("hidden");
    el("ruleEditorTitle").textContent = rule ? "编辑规则" : "新建规则";
    if (!rule) {
      form.elements.priority.value = 100;
      form.elements.delay_min_seconds.value = 2;
      form.elements.delay_max_seconds.value = 5;
      form.elements.cooldown_seconds.value = 600;
      form.elements.enabled.checked = true;
      return;
    }
    ["id", "name", "priority", "scope_item_id", "match_type", "action", "risk_level",
      "reply_template", "delay_min_seconds", "delay_max_seconds", "cooldown_seconds"].forEach(function (key) {
      if (form.elements[key]) form.elements[key].value = rule[key] == null ? "" : rule[key];
    });
    form.elements.patterns.value = rule.patterns.join("\n");
    form.elements.enabled.checked = rule.enabled;
    el("ruleEditor").scrollIntoView({behavior: "smooth", block: "start"});
  }
  function closeRuleEditor() {
    state.editingRule = null;
    el("ruleEditor").classList.add("hidden");
  }
  function rulePayload(rule, enabledOverride) {
    return {
      name: rule.name,
      priority: rule.priority,
      enabled: enabledOverride == null ? rule.enabled : enabledOverride,
      scope_item_id: rule.scope_item_id || null,
      match_type: rule.match_type,
      patterns: rule.patterns,
      conditions: rule.conditions || {},
      action: rule.action,
      reply_template: rule.reply_template || "",
      risk_level: rule.risk_level || "low",
      delay_min_seconds: rule.delay_min_seconds,
      delay_max_seconds: rule.delay_max_seconds,
      cooldown_seconds: rule.cooldown_seconds
    };
  }
  async function saveRule(event) {
    event.preventDefault();
    var form = new FormData(event.target);
    var patterns = String(form.get("patterns") || "").split(/\n+/).map(function (item) {
      return item.trim();
    }).filter(Boolean);
    var payload = {
      name: String(form.get("name") || "").trim(),
      priority: Number(form.get("priority")),
      enabled: form.get("enabled") === "on",
      scope_item_id: String(form.get("scope_item_id") || "").trim() || null,
      match_type: form.get("match_type"),
      patterns: patterns,
      conditions: state.editingRule ? (state.editingRule.conditions || {}) : {},
      action: form.get("action"),
      reply_template: String(form.get("reply_template") || "").trim(),
      risk_level: form.get("risk_level"),
      delay_min_seconds: Number(form.get("delay_min_seconds")),
      delay_max_seconds: Number(form.get("delay_max_seconds")),
      cooldown_seconds: Number(form.get("cooldown_seconds"))
    };
    try {
      var id = form.get("id");
      await api(id ? "/api/rules/" + id : "/api/rules", {
        method: id ? "PUT" : "POST", body: JSON.stringify(payload)
      });
      toast("规则已保存");
      closeRuleEditor();
      await loadRules();
    } catch (error) { toast(error.message, true); }
  }
  async function toggleRule(id) {
    var rule = state.rules.find(function (item) { return item.id === Number(id); });
    if (!rule) return;
    try {
      await api("/api/rules/" + id, {method: "PUT", body: JSON.stringify(rulePayload(rule, !rule.enabled))});
      await loadRules();
    } catch (error) { toast(error.message, true); }
  }
  async function deleteRule(id) {
    if (!window.confirm("确定删除这条规则吗？")) return;
    try {
      await api("/api/rules/" + id, {method: "DELETE"});
      toast("规则已删除");
      await loadRules();
    } catch (error) { toast(error.message, true); }
  }

  async function loadConversations() {
    try {
      state.conversations = await api("/api/conversations");
      renderConversations();
      if (state.selectedConversation) {
        var fresh = state.conversations.find(function (item) { return item.id === state.selectedConversation.id; });
        if (fresh) state.selectedConversation = fresh;
      }
    } catch (error) { toast(error.message, true); }
  }
  function renderConversations() {
    var rows = state.conversations.map(function (conversation) {
      var active = state.selectedConversation && state.selectedConversation.id === conversation.id;
      var flag = conversation.needs_attention ? "<small>待人工</small>" : conversation.manual ? "<small>人工中</small>" : "";
      return "<button class='conversation " + (active ? "active" : "") + "' data-conversation='" +
        esc(conversation.id) + "'><strong><span>" + esc(conversation.buyer_name || conversation.buyer_id) +
        "</span>" + flag + "</strong><p>" + esc(conversation.last_message) + "</p></button>";
    }).join("");
    el("conversationList").innerHTML = rows || "<div class='empty'>暂无会话</div>";
  }
  async function selectConversation(id) {
    var conversation = state.conversations.find(function (item) { return item.id === id; });
    if (!conversation) return;
    state.selectedConversation = conversation;
    renderConversations();
    el("chatBuyer").textContent = conversation.buyer_name || conversation.buyer_id;
    el("chatMeta").textContent = "商品 " + (conversation.item_id || "未知") + (conversation.manual ? " · 人工接管中" : " · 自动判断中");
    el("manualToggleButton").disabled = false;
    el("manualToggleButton").textContent = conversation.manual ? "恢复自动判断" : "人工接管";
    el("manualSendText").disabled = false;
    el("manualSendButton").disabled = false;
    try {
      var messages = await api("/api/conversations/" + encodeURIComponent(id) + "/messages");
      el("messageList").innerHTML = messages.map(function (message) {
        return "<div class='message " + (message.direction === "outbound" ? "outbound" : "") + "'>" +
          esc(message.text) + "<small>" + esc(formatTime(message.created_at)) + " · " + esc(message.status) + "</small></div>";
      }).join("") || "<div class='empty'>暂无消息</div>";
      el("messageList").scrollTop = el("messageList").scrollHeight;
    } catch (error) { toast(error.message, true); }
  }
  async function toggleManualConversation() {
    if (!state.selectedConversation) return;
    var desired = !state.selectedConversation.manual;
    try {
      await api("/api/conversations/" + encodeURIComponent(state.selectedConversation.id) + "/manual", {
        method: "PUT", body: JSON.stringify({manual: desired})
      });
      toast(desired ? "已人工接管" : "已恢复自动判断");
      await loadConversations();
      await selectConversation(state.selectedConversation.id);
    } catch (error) { toast(error.message, true); }
  }
  async function sendManualMessage(event) {
    event.preventDefault();
    if (!state.selectedConversation) return;
    var text = el("manualSendText").value.trim();
    if (!text) return;
    if (!window.confirm("确定向该买家发送这条消息并接管会话吗？")) return;
    try {
      await api("/api/conversations/" + encodeURIComponent(state.selectedConversation.id) + "/send", {
        method: "POST", body: JSON.stringify({text: text})
      });
      el("manualSendText").value = "";
      toast("消息已发送");
      await loadConversations();
      await selectConversation(state.selectedConversation.id);
    } catch (error) { toast(error.message, true); }
  }

  async function loadLogs() {
    try {
      var logs = await api("/api/logs");
      el("riskLogs").innerHTML = logs.risks.map(function (item) {
        return "<div class='log-item'><strong><span>" + esc(item.level + " · " + item.event_type) +
          "</span><time>" + esc(formatTime(item.created_at)) + "</time></strong><p>" + esc(item.detail) + "</p></div>";
      }).join("") || "<div class='empty'>暂无风险事件</div>";
      el("auditLogs").innerHTML = logs.audit.map(function (item) {
        return "<div class='log-item'><strong><span>" + esc(item.action) + "</span><time>" +
          esc(formatTime(item.created_at)) + "</time></strong><p>" + esc(item.detail) + "</p></div>";
      }).join("") || "<div class='empty'>暂无操作日志</div>";
    } catch (error) { toast(error.message, true); }
  }

  function bindEvents() {
    document.querySelectorAll(".nav").forEach(function (node) {
      node.addEventListener("click", function () { showPage(node.dataset.page); });
    });
    el("autoReplyToggle").addEventListener("change", toggleAutoReply);
    el("autoDeliveryToggle").addEventListener("change", toggleAutoDelivery);
    el("debugForm").addEventListener("submit", injectDebug);
    el("productForm").addEventListener("submit", saveProduct);
    el("productReset").addEventListener("click", resetProductForm);
    el("productRows").addEventListener("click", function (event) {
      var edit = event.target.dataset.productEdit;
      var remove = event.target.dataset.productDelete;
      if (edit) editProduct(edit);
      if (remove) deleteProduct(remove);
    });
    el("deliveryForm").addEventListener("submit", saveDeliveryRule);
    el("deliveryReset").addEventListener("click", resetDeliveryForm);
    el("deliveryRuleRows").addEventListener("click", function (event) {
      var edit = event.target.dataset.deliveryEdit;
      var remove = event.target.dataset.deliveryDelete;
      if (edit) editDeliveryRule(edit);
      if (remove) deleteDeliveryRule(remove);
    });
    el("debugPaidForm").addEventListener("submit", injectPaidOrder);
    el("refreshDeliveryLogs").addEventListener("click", loadDelivery);
    el("newRuleButton").addEventListener("click", function () { openRuleEditor(null); });
    el("cancelRuleButton").addEventListener("click", closeRuleEditor);
    el("ruleForm").addEventListener("submit", saveRule);
    el("ruleRows").addEventListener("click", function (event) {
      var edit = event.target.dataset.ruleEdit;
      var toggle = event.target.dataset.ruleToggle;
      var remove = event.target.dataset.ruleDelete;
      if (edit) openRuleEditor(state.rules.find(function (item) { return item.id === Number(edit); }));
      if (toggle) toggleRule(toggle);
      if (remove) deleteRule(remove);
    });
    el("refreshConversations").addEventListener("click", loadConversations);
    el("conversationList").addEventListener("click", function (event) {
      var node = event.target.closest("[data-conversation]");
      if (node) selectConversation(node.dataset.conversation);
    });
    el("manualToggleButton").addEventListener("click", toggleManualConversation);
    el("manualSendForm").addEventListener("submit", sendManualMessage);
  }

  bindEvents();
  loadStatus();
  window.setInterval(loadStatus, 5000);
})();
