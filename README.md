# 集鸡蛋铺接单助手

基于 NiceGUI + pywebview 的桌面接单助手：订单大厅轮询 / 自动抢单 / 订单管理 /
微信监听提醒 / 鸣潮（库街区）数据面板与签到，深色自绘界面 + 自定义背景图。

## 目录结构

```
JiJidanpu
├─ jdp_bootstrap.py      打包版唯一入口：引导器（设环境变量 → 加载 src\ 业务代码）
├─ run.bat               源码模式启动（免打包，数据与打包版共用）
├─ build.bat             一键打包（PyInstaller onedir）
├─ assets\               图标 / 版本信息（backgrounds\ 为用户背景图，不入库）
├─ src\                  业务代码（应用内更新包只覆盖这一层）
│  ├─ Jidanpu_UI.py     界面装配入口：补丁 / 全局样式 / 页面骨架 build / 启动逻辑
│  ├─ jdp_common.py     公共常量与工具：目录定位、设置读写、JSON/缓存
│  ├─ jdp_crawler.py    爬虫子进程管理
│  ├─ jdp_site.py       站点接口封装（大厅 / 订单 / 图片）
│  ├─ jdp_pollers.py    订单轮询器（大厅 / 我的订单）
│  ├─ jdp_data.py       数据汇总
│  ├─ jdp_pages_*.py    各页面渲染（home / orders / private / wuwa / me / settings）
│  ├─ jdp_wuwa_api.py   库街区 API：登录、今日数据、签到、缓存
│  ├─ jdp_wuwa_login.py 库街区手机验证码登录（含极验）
│  ├─ jdp_wwswitch.py   鸣潮服务器切换（vendored ww-manager 封装）
│  ├─ jdp_wechat.py     微信群消息监听
│  ├─ jdp_notify.py     系统通知 / 窗口可见性
│  ├─ jdp_tray.py       托盘图标
│  ├─ jdp_game.py       游戏启动 / 进程检测
│  ├─ jdp_login.py      站点登录页
│  ├─ jdp_appearance.py 外观（背景图 / 主题 / 窗口样式）
│  ├─ jdp_order_images.py 订单图片拖拽 / 上传 / 预览
│  ├─ jdp_widgets.py    通用小组件
│  ├─ jdp_styles.py     全局 CSS
│  ├─ jdp_updater.py    应用内更新（对比 GitHub → 下载覆盖 app\ → 重启）
│  ├─ Jidanpu.py        爬虫主脚本（大厅 / 订单数据抓取）
│  ├─ Jidanpu_new.py    登录态检测与订单写入
│  ├─ get_img.py        订单图片获取
│  ├─ auth.py           登录凭证与业务接口公共封装
│  ├─ config.py         账号配置（config.json / 环境变量）
│  ├─ win_frame.py      自绘窗口边框（frameless / native）
│  └─ ww_manager\       鸣潮 CLI Manager（vendored）
├─ 运行数据              *.json（订单 / 登录凭证 / 设置缓存）、images\、exports\、order_img\
└─ 环境                  .venv\（本地虚拟环境，不入库）
```

## 打包与应用内更新

exe 本体只包含**引导器 + 三方依赖**，业务代码外置在 exe 旁的 `app\` 目录：

```
JidanpuApp\
├─ JidanpuApp.exe      ← 引导器 + 依赖（应用内更新不动它）
├─ app\                ← 业务代码（更新包只覆盖这个目录）
│  ├─ *.py  ww_manager\  assets\
│  └─ version.json     ← 当前 commit 记录，更新时用来对比
└─ *.json images\ ...  ← 运行数据
```

- 打包：`build.bat` 一键完成（打包 → 复制业务代码到 `app\` → 按 git HEAD 写
  `version.json` → 同步一份可运行副本到 `D:\JidanpuApp`）
- 更新：应用启动 6 秒后后台对比 GitHub `main` 最新 commit 与本地
  `version.json`，有新版弹「发现新版本」确认框，点「立即更新」即下载源码包
  覆盖 `app\` 并重启，**无需重新打包 exe**
- 源码模式不启用应用内更新（更新自己就是 `git pull`）

## 开发

```powershell
# 安装依赖后，源码运行（数据目录指向打包版位置，两套共用一份数据）
.\run.bat

# 浏览器预览（不开原生窗口）
$env:JIDANPU_WEB='1'; .\.venv\Scripts\python.exe Jidanpu_UI.py
```

注意：

- 业务代码 `*.py` 必须保持在 `src\` 下、入口 `jdp_bootstrap.py` 在仓库根——
  应用内更新包（zip 里 `src\` 平铺到 `app\`）、模块间 import、打包收集
  三条链路都依赖这个结构
- `*.json`、`images\`、`exports\`、`order_img\`、`assets\backgrounds\` 都是
  本机用户数据，已加入 `.gitignore`，绝不入库
- `build.bat` 必须保持 GBK 编码 + CRLF 换行（cmd 代码页 936）
