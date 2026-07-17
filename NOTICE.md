# 技术与合规说明

本项目通过闲鱼网页内部使用的 HTTP / WebSocket 协议实现消息连接。这些协议不是面向普通个人卖家的稳定开放 API，可能随平台更新而失效，也可能触发登录验证或风控。

协议研究参考了以下公开项目的行为与公开说明：

- https://github.com/cv-cat/XianYuApis
- https://github.com/shaxiu/XianyuAutoAgent
- https://github.com/zhinianboke/xianyu-auto-reply

本项目没有复制这些项目的完整业务系统、管理后台或自动发货逻辑。若要公开分发或商业化，请在发布前单独完成平台条款、软件许可证、隐私和数据安全审查。

使用者只能连接自己有权操作的账号，并应避免批量骚扰、平台外交易、规避验证或其他违反平台规则的行为。
