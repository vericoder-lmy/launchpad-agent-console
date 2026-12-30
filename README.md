# launchpad-agent-console

把闲置的 Novation Launchpad Mini MK3 变成 AI 控制台：看灯知道每个会话在干什么，按键切换、批准、说话、发送。
支持 **Codex**、**Claude 桌面版**、**Antigravity**。不拆机，不刷固件，退出程序后它还是一台普通的 Launchpad。

*Turn an idle Launchpad Mini MK3 into a control surface for Codex, Claude Desktop and Antigravity on Windows: session status lights, approve / deny, dictation, send, and 63 animated wallpapers that can follow what each AI is doing. No firmware changes. The docs and the interface are in Chinese.*

![把 Launchpad 变成 AI 控制台](docs/hero.jpg)

## 能做什么

- **会话灯**：8 个会话一人一盏灯。白是空闲，彩色渐变是干活中，绿是做完了，橙是等你批准，红是出错。按一下跳过去。
- **批准和拒绝**：绿键要按住才批准，Codex 是 0.5 秒，危险命令 1.5 秒；红键短按拒绝。Codex 的完整命令会先显示在屏幕上。程序绝不自动批准。
- **切换软件**：按键跟随眼前的窗口，也有三个键直接切到 Codex、Claude、Antigravity。
- **三家总览**：整块灯板同时显示三家 AI。每家两排，上排是厂家的颜色，干活时有白光走过，等你批准时闪烁；下排是每个会话的状态，按一下跳过去。
- **语音**：在 AI 软件里用它自带的听写，在其他软件里用 Windows 语音输入。
- **强制发送**：不管在哪个软件，按一下就是回车。AI 正在等批准时不发，免得误批准。
- **推理强度**：轻度、中、高、极高、Ultra，五个键直达（Codex）。
- **63 款动态壁纸**：可以统一，也可以每个软件用自己的，还可以跟着状态换：干活中、做完了、等你批准、出错，各用一款。
- **三套主题**：每个 AI 有一个自己的主角来演所有状态。Codex 是那颗球，Claude 是像素小人，Antigravity 是彩色拱形，网页上一键换整套。
- **流畅**：每秒 40 帧，间隔均匀，不会一顿一顿。
- **网页设置**：80 个键的功能和颜色都能改，网页上的灯和设备同步，改完马上生效。
- **托盘图标**：打开设置、切换总览、自检、重启，也可以设成开机自动启动。

![网页设置](docs/web_keys.jpg)

![给每个软件的每个状态选壁纸](docs/web_walls.jpg)

![三家总览](docs/overview.png)

![三套状态主题](docs/walls_sets.png)

![63 款壁纸](docs/walls.png)

## 需要什么

- Windows 10 或 11（只在 Windows 11 上测试过）
- Launchpad **Mini MK3**。其他型号没有测试，现在也不会被识别
- [Python 3.10 或更新版本](https://www.python.org/downloads/)，安装时勾选 Add python.exe to PATH

不用再装别的库。

## 开始使用

1. 点本页右上角的 **Code > Download ZIP**，解压到一个固定的文件夹（或者用 `git clone`）。
2. 用 USB 线插上 Launchpad，关掉正在使用它的音乐软件。
3. 双击 `自检.bat`，它会逐项检查，有问题会说明怎么处理。
4. 双击 `启动.cmd`，灯亮起来就好了。停止用 `停止.cmd`。
5. 想用按键批准 Codex 的请求：在这个文件夹里运行 `python install.py`，再到 Codex 的 **设置 > Hooks** 里信任它。
6. 改按键、换壁纸：点任务栏右下角的紫色九宫格图标，或者双击 `网页设置.bat`。右键点图标可以自检、重启、退出，也可以打开开机自动启动。
7. 想同时看三家 AI 的工作情况：在设置网页的「灯板显示」里选「三家总览」。按左下角第 4 个键也能打开，按住 1 秒回到壁纸。

以管理员身份运行的软件收不到普通程序的按键，需要时改用 `管理员启动.cmd`。
每个键的说明、语音和常见问题见 [使用说明.md](使用说明.md)。

## 三个软件分别支持什么

| 功能 | Codex | Claude 桌面版 | Antigravity |
|---|---|---|---|
| 会话列表和跳转 | 有 | 有 | 有 |
| 会话状态灯、状态壁纸 | 全部状态 | 当前会话：干活中、做完未看、等批准；离开时在干活的继续亮 ¹ | 干活中、做完未看、等批准 |
| 批准 / 拒绝 | 有，带屏幕提示 | 有 ¹ | 有 ¹ |
| 语音、发送、停止、新会话 | 有 | 有 ¹ | 有 ¹ |
| 推理强度 | 有 | 没有 | 没有 |

¹ 已经写好并通过模拟测试，还没有逐项在真实会话里验证。欢迎反馈。

## 它是怎么工作的

```
Launchpad  <-- USB MIDI -->  main.py  -->  Codex / Claude / Antigravity
                                |
                          127.0.0.1 上的设置网页
```

- **按键**：设备切到编程模式后，按下第 81 号键会发来 `90 51 7F`（按下、键号、力度）。
- **灯**：每盏灯用红、绿、蓝三个 0～127 的数控制，例如 `F0 00 20 29 02 0D 03  03 51 7F 00 00  F7` 把第 81 号灯点成红色。每秒 40 帧，只发送变了颜色的灯。
- **Codex 的状态**来自本机会话记录（只读），批准用官方的 hook。
- **Claude 和 Antigravity** 通过 Windows 的界面自动化读取会话列表和按钮，按名字定位，不靠坐标。

## 隐私和安全

- 程序不联网、不上传任何东西。设置网页和控制台只监听 `127.0.0.1`，并用随机令牌校验。
- 会读取本机的 Codex 会话记录、Antigravity 的会话状态和窗口上的会话标题，用来决定灯的颜色。
- `install.py` 只在 `~/.codex/hooks.json` 里追加一条，改之前先备份；`python install.py --remove` 可以移除。
- 按键设置和日志存在 `data` 文件夹，不会进仓库。
- 语音由各软件或 Windows 自己处理。Windows 语音输入会把声音发给微软识别。

## 已知的限制

- 这些软件更新后，按钮或快捷键可能改名，对应的键会暂时失效。
- Windows 的 MIDI 服务偶尔会卡死，灯不动、按键没反应。双击 `修复灯板.bat`，按提示操作。
- 浏览器里的网页版对话没有状态灯。
- 运行时会占用 Launchpad，音乐软件不能同时使用它。

## 开发

```
python -m unittest tests.test_all     # 不需要设备，也不会操作真的窗口
python tests/web_check.py             # 设置网页，需要 Edge 和 aiohttp
```

壁纸都在 `wallpaper.py`，每款是一个函数 `(x, y, t) -> 颜色`，加一款只要写一个函数。

## 许可

代码使用 [MIT 许可](LICENSE)，第三方内容见 [THIRD_PARTY.md](THIRD_PARTY.md)。

这是个人项目，与 Novation、OpenAI、Anthropic、Google 都没有关系。
Launchpad 是 Novation 的商标，Codex、Claude、Antigravity 的名称和标志归各自公司所有，这里只用来说明支持哪些产品。
