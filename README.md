# 闲鱼判断式自动回复助手

本地运行、单账号、纯规则判断的闲鱼自动回复 MVP。第一版不调用 AI，不包含自动议价、自动发货、批量上架或自动评价。

## 已实现

- 闲鱼 WebSocket 消息连接、心跳、重连和令牌刷新
- 模拟连接器，可在不连接真实账号时验收完整流程
- 消息解析、持久化和消息 ID 去重
- 精确匹配、包含任一、包含全部、开头匹配和正则规则
- 商品专属规则、商品资料条件和回复模板变量
- 规则优先级、随机发送延迟和规则冷却
- 议价、售后争议、平台外交易转人工
- 卖家人工回复后自动暂停会话
- 每分钟/每小时发送上限和连续失败熔断
- 商品资料、规则、消息、风险与日志管理后台
- Cookie 使用 macOS 钥匙串保存，后台和数据库不展示 Cookie
- 预留 AI ReplyProvider 接口，但第一版不会加载或调用 AI

## 本地启动

需要 Python 3.11 或更高版本。

```bash
git clone https://github.com/chengchengliai-hue/xianyu-reply-assistant.git
cd xianyu-reply-assistant
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
cp .env.example .env
python -m app.cli serve
```

打开 http://127.0.0.1:8765 。默认是 `mock` 模拟模式，默认自动回复关闭。

## 先在模拟模式验收

1. 在“商品资料”添加 `demo-item`，设置商品名称和在售状态。
2. 回到控制台开启自动回复。
3. 使用“模拟消息测试”输入“还在吗”“包邮吗”“最低多少”等内容。
4. 在“消息中心”查看自动回复或待人工状态。
5. 在“风险与日志”检查命中规则、冷却和操作记录。

模拟模式不会访问闲鱼，也不会产生任何真实发送行为。

## 连接自己的闲鱼测试账号

不要把 Cookie 发送给任何人，也不要粘贴到聊天或提交进 Git。

```bash
source .venv/bin/activate
python -m app.cli set-cookie
```

将 `.env` 改为：

```dotenv
XIANYU_CONNECTOR=xianyu
XIANYU_ENABLED=true
AUTO_REPLY_DEFAULT=false
```

重启服务。确认左下角显示消息连接在线后，先检查商品资料和规则，再从控制台手动开启自动回复。

检查 Cookie 是否存在：

```bash
python -m app.cli cookie-status
```

删除 Cookie：

```bash
python -m app.cli clear-cookie
```

## 默认安全行为

- 自动回复默认关闭。
- 未命中规则时保持沉默。
- 议价、退款、投诉、故障和平台外交易转人工。
- 缺少模板所需商品资料时转人工，不发送空内容。
- 同一会话相同规则默认冷却 10 分钟。
- 卖家人工回复或从后台手动发送后，默认接管 30 分钟。
- 连续发送失败三次会关闭全局自动回复。
- 服务默认只监听 `127.0.0.1`，不应直接暴露到公网。

## 模板变量

- `{商品ID}`
- `{商品名称}`
- `{商品价格}`
- `{包邮说明}`
- `{发货时间}`
- `{成色说明}`
- `{维修说明}`
- `{库存说明}`
- `{自提说明}`

变量没有填写时，该回复不会发送，而是转人工。

## 运行测试

```bash
source .venv/bin/activate
pytest -q
```

## 重要限制

闲鱼连接层依赖网页内部协议，不是面向普通个人卖家的官方稳定接口。平台升级后可能需要更新；遇到滑块、人脸验证、异常登录或风控提示时，应立即关闭自动回复并人工处理。建议只用低价值测试账号完成验证。

更多来源和发布前审查事项见 [NOTICE.md](NOTICE.md)。
