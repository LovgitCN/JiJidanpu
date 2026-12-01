# 集鸡蛋铺接单助手

基于 NiceGUI + pywebview 的桌面接单助手：订单大厅轮询 / 自动抢单 / 订单管理 /
微信监听提醒 / 鸣潮（库街区）数据面板与签到，深色自绘界面 + 自定义背景图。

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
$env:JIDANPU_WEB='1'; .\.venv\Scripts\python.exe src\Jidanpu_UI.py
```

注意：

- 业务代码 `*.py` 必须保持在 `src\` 下、入口 `jdp_bootstrap.py` 在仓库根——
  应用内更新包（zip 里 `src\` 平铺到 `app\`）、模块间 import、打包收集
  三条链路都依赖这个结构
- `*.json`、`images\`、`exports\`、`order_img\`、`assets\backgrounds\` 都是
  本机用户数据，已加入 `.gitignore`，绝不入库
- `build.bat` 必须保持 GBK 编码 + CRLF 换行（cmd 代码页 936）
