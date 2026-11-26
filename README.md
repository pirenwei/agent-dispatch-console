# 智能体调度台

万事利数智中心出品。项目组可以把订单、设计任务或工作流的执行事件上报到独立的调度台。在浏览器选择一项任务，即可沿调用关系点选节点、查看反馈和回放执行过程。调度台支持多个项目，各项目保留自己的业务系统、智能体和模型供应商。

[打开调度台](https://opc.wensli.cn/dispatch) · [接入方法及工具](https://opc.wensli.cn/dispatch/#tools) · [开发手册](https://opc.wensli.cn/dispatch/#manual) · [TC68 花型生成实践](https://opc.wensli.cn/dispatch/#tc68) · [GitHub 仓库](https://github.com/pirenwei/agent-dispatch-console)

织联买卖双方可直接进入[订单调度现场](https://opc.wensli.cn/dispatch/orders/)查看订单执行反馈。旧接入前缀 `/agent-dispatch/` 继续兼容已有链接、读票和事件上报。

## 在托管站试用

1. 打开「接入方法及工具」，点击「创建试用项目」，保存本次显示的项目密钥。
2. 点击「写入示例回执」，再点「查看任务图谱」。图中每个节点可以点选，时间线支持回放。该示例使用试用回执。
3. 接入自己的服务时，在后端将 `DISPATCH_BASE_URL` 设为 `https://opc.wensli.cn/dispatch`，项目密钥设为 `DISPATCH_PROJECT_TOKEN`。也可以用 `DISPATCH_TOKEN_FILE` 指向只允许服务账号读取的密钥文件。下载 [Python 客户端示例](https://opc.wensli.cn/dispatch/downloads/example.py)，运行 `python3 example.py` 验证连通性。
4. 将示例调用放到业务系统实际接收任务、调用模型、等待回调、完成或失败的位置。业务系统负责执行和重试。调度台按照收到的回执更新图谱，并提供单个任务的短期只读链接。

共享试用空间有效期为 24 小时。每次领取的项目相互隔离，试用任务仅对持有对应授权的人可见。需要跨天稳定接入，可向部署方申请正式项目，也可从源码自行部署。写入密钥仅供业务后端使用。

## 在本机运行

需要 Python 3.9 或更高版本及其标准库 SQLite 模块。

```sh
python3 tools/package_source.py
export DISPATCH_DATA_DIR="$PWD/data"
python3 server/main.py
```

打开 [本机查看器](http://127.0.0.1:18876/)。在另一终端进入同一目录，创建正式项目并运行上报示例。请选择自己有权限的密钥文件路径，使用全新的文件名。

```sh
export DISPATCH_DATA_DIR="$PWD/data"
export DISPATCH_BASE_URL="http://127.0.0.1:18876"
export DISPATCH_TOKEN_FILE="$DISPATCH_DATA_DIR/design-studio.token"
python3 tools/manage.py create-project design-studio --token-file "$DISPATCH_TOKEN_FILE"
python3 tools/example.py
```

试用密钥和正式项目密钥都能通过同一事件接口写入。正式项目可以单独提供面向访客的标题与节点摘要，再决定是否发布。买卖双方的业务权限由原系统校验，嵌入项目详情时应由业务后端为获准查看的用户签发短期读票。

## 独立部署

静态查看器位于 `public/`，服务端位于 `server/`，数据写入 `DISPATCH_DATA_DIR`。为服务进程配置独立的持久化磁盘、网络监听地址 `DISPATCH_HOST` 和端口 `DISPATCH_PORT`。在反向代理终止 HTTPS。如部署在子路径，将该路径连同末尾斜杠映射到服务根路径。站点根、API、下载和文档须使用同一个公开前缀。

在 HTTPS 代理后部署时，将 `DISPATCH_ORIGINS` 设为浏览器实际访问的来源，例如 `https://console.example.org`。每个允许的来源只包含协议、主机与端口，多个来源用逗号分隔。默认只允许同源页面嵌入查看器。跨域 iframe 部署需另外设置 `DISPATCH_FRAME_ORIGINS`，填写允许嵌入的业务站点完整 HTTPS 来源。

使用 Docker 自托管时，可在源码根目录执行以下命令。站内下载文件先由清单生成，然后随镜像交付。命名卷用于保存业务事件和项目凭证摘要。

```sh
python3 tools/package_source.py
docker build -t agent-dispatch-console:1.0.1 .
docker run -d --name agent-dispatch-console --restart unless-stopped \
  -p 127.0.0.1:18876:18876 -v dispatch-data:/var/lib/dispatch \
  -e DISPATCH_ORIGINS=http://127.0.0.1:18876 agent-dispatch-console:1.0.1
```

备份应使用 SQLite 在线备份接口或停机后的完整数据目录快照，恢复后核对项目、任务和回执。公开源包只包含 [源码清单](SOURCE-MANIFEST) 中列出的文件。从相同源码运行 `python3 tools/package_source.py` 可以重新生成站内下载文件。

## 开发与许可

[OpenAPI 契约](tools/openapi.json) · [上报示例](tools/example.py) · [项目管理工具](tools/manage.py) · [TC68 离线动效样例](public/tc68-demo.html)

测试使用 `python3 -m unittest discover -s tests`。TC68 动效样例使用合成轨迹，正式接入时以项目组实际产生的回执为准。源码采用 [MIT License](LICENSE)。品牌、素材和业务数据的权利说明见 [NOTICE](NOTICE.md)。
