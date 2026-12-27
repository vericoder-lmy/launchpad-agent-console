# -*- coding: utf-8 -*-
"""Launchpad Mini MK3 自检：识别设备、读固件版本、点灯、读按键。
只用 Windows 自带的 winmm，不需要装任何库。结束时恢复 Live 模式。
用法: python tools/probe.py [监听秒数，默认 25]
"""
import ctypes as C
import sys
import time
from ctypes import wintypes as W

sys.stdout.reconfigure(encoding="utf-8")
mm = C.WinDLL("winmm")
H = C.c_void_p
PTR = C.c_size_t


class INCAPS(C.Structure):
    _fields_ = [("mid", W.WORD), ("pid", W.WORD), ("ver", W.UINT),
                ("name", W.WCHAR * 32), ("sup", W.DWORD)]


class OUTCAPS(C.Structure):
    _fields_ = [("mid", W.WORD), ("pid", W.WORD), ("ver", W.UINT),
                ("name", W.WCHAR * 32), ("tech", W.WORD), ("voices", W.WORD),
                ("notes", W.WORD), ("mask", W.WORD), ("sup", W.DWORD)]


class HDR(C.Structure):
    _fields_ = [("data", C.c_void_p), ("len", W.DWORD), ("rec", W.DWORD),
                ("user", PTR), ("flags", W.DWORD), ("next", C.c_void_p),
                ("res", PTR), ("off", W.DWORD), ("res2", PTR * 8)]


CB = C.WINFUNCTYPE(None, H, W.UINT, PTR, PTR, PTR)
mm.midiInGetDevCapsW.argtypes = [PTR, C.POINTER(INCAPS), W.UINT]
mm.midiOutGetDevCapsW.argtypes = [PTR, C.POINTER(OUTCAPS), W.UINT]
mm.midiInOpen.argtypes = [C.POINTER(H), W.UINT, CB, PTR, W.DWORD]
mm.midiOutOpen.argtypes = [C.POINTER(H), W.UINT, PTR, PTR, W.DWORD]
for f in ("midiInPrepareHeader", "midiInAddBuffer", "midiInUnprepareHeader",
          "midiOutPrepareHeader", "midiOutLongMsg", "midiOutUnprepareHeader"):
    getattr(mm, f).argtypes = [H, C.POINTER(HDR), W.UINT]
for f in ("midiInStart", "midiInStop", "midiInReset", "midiInClose", "midiOutClose"):
    getattr(mm, f).argtypes = [H]


def ports():
    ins, outs = [], []
    for i in range(mm.midiInGetNumDevs()):
        c = INCAPS()
        mm.midiInGetDevCapsW(i, C.byref(c), C.sizeof(c))
        ins.append(c.name)
    for i in range(mm.midiOutGetNumDevs()):
        c = OUTCAPS()
        mm.midiOutGetDevCapsW(i, C.byref(c), C.sizeof(c))
        outs.append(c.name)
    return ins, outs


def check(code, what):
    if code:
        raise SystemExit(f"{what} 失败，winmm 错误码 {code}（4 = 端口被别的程序占用）")


def send(hout, data):
    buf = C.create_string_buffer(bytes(data), len(data))
    h = HDR(data=C.cast(buf, C.c_void_p), len=len(data))
    check(mm.midiOutPrepareHeader(hout, C.byref(h), C.sizeof(h)), "准备 SysEx")
    check(mm.midiOutLongMsg(hout, C.byref(h), C.sizeof(h)), "发送 SysEx")
    end = time.time() + 2
    while not h.flags & 1 and time.time() < end:
        time.sleep(0.002)
    mm.midiOutUnprepareHeader(hout, C.byref(h), C.sizeof(h))


NOVATION = [0xF0, 0x00, 0x20, 0x29, 0x02, 0x0D]


def main():
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 25
    ins, outs = ports()
    print("输入端口:", ins)
    print("输出端口:", outs)
    # 手册：Windows 上第二个接口才是 MIDI 口，第一个是 DAW 口
    li = [i for i, n in enumerate(ins) if "LPMiniMK3" in n]
    lo = [i for i, n in enumerate(outs) if "LPMiniMK3" in n]
    if not li or not lo:
        raise SystemExit("没找到 LPMiniMK3 端口")
    pi = next((i for i in li if ins[i].startswith("MIDIIN2")), li[-1])
    po = next((i for i in lo if outs[i].startswith("MIDIOUT2")), lo[-1])
    print(f"使用: 输入[{pi}] {ins[pi]} / 输出[{po}] {outs[po]}")

    events, longs = [], []
    bufs = [C.create_string_buffer(256) for _ in range(4)]
    hdrs = [HDR(data=C.cast(b, C.c_void_p), len=256) for b in bufs]

    @CB
    def cb(_h, msg, _i, p1, _p2):
        if msg == 0x3C3:      # MIM_DATA
            events.append((time.time(), p1 & 0xFF, p1 >> 8 & 0xFF, p1 >> 16 & 0xFF))
        elif msg == 0x3C4:    # MIM_LONGDATA
            h = C.cast(p1, C.POINTER(HDR)).contents
            if h.rec:
                longs.append(C.string_at(h.data, h.rec))

    hin, hout = H(), H()
    check(mm.midiOutOpen(C.byref(hout), po, 0, 0, 0), "打开输出")
    check(mm.midiInOpen(C.byref(hin), pi, cb, 0, 0x30000), "打开输入")
    try:
        for h in hdrs:
            mm.midiInPrepareHeader(hin, C.byref(h), C.sizeof(h))
            mm.midiInAddBuffer(hin, C.byref(h), C.sizeof(h))
        mm.midiInStart(hin)

        send(hout, [0xF0, 0x7E, 0x7F, 0x06, 0x01, 0xF7])
        time.sleep(0.5)
        for r in longs:
            print("身份应答:", r.hex(" "))
            if r[5:10] == bytes([0x00, 0x20, 0x29, 0x13, 0x01]):
                print("=> 确认是 Launchpad Mini MK3，固件版本字节:", list(r[12:-1]))
        if not longs:
            print("没有收到身份应答")

        send(hout, NOVATION + [0x0E, 1, 0xF7])      # Programmer 模式
        time.sleep(0.1)
        spec = []
        states = [(127, 127, 127), (0, 30, 127), (0, 127, 20), (127, 60, 0), (127, 0, 0)]
        for k, rgb in enumerate(states):            # 顶行：空闲/干活/完成/等你/出错
            spec += [3, 81 + k, *rgb]
        for p in (11, 12, 21, 22):                  # 左下 2x2 = 批准
            spec += [3, p, 0, 127, 20]
        for p in (17, 18, 27, 28):                  # 右下 2x2 = 拒绝
            spec += [3, p, 127, 0, 0]
        spec += [2, 99, 9]                          # logo 呼吸
        t = time.perf_counter()
        send(hout, NOVATION + [0x03] + spec + [0xF7])
        print(f"点灯发送耗时 {1000 * (time.perf_counter() - t):.1f} ms；开始监听 {secs:.0f} 秒")

        end, done = time.time() + secs, 0
        while time.time() < end:
            while done < len(events):
                _, s, a, b = events[done]
                done += 1
                if s & 0xF0 in (0x90, 0xB0):
                    kind = "格子" if s & 0xF0 == 0x90 else "圆键"
                    print(f"{kind} {a} {'按下' if b else '松开'} (值 {b})")
                    rgb = (127, 127, 127) if b else (0, 40, 40)
                    send(hout, NOVATION + [0x03, 3, a, *rgb, 0xF7])
            time.sleep(0.005)
        print(f"共收到 {done} 条按键消息")
    finally:
        send(hout, NOVATION + [0x0E, 0, 0xF7])      # 恢复 Live 模式
        mm.midiInStop(hin)
        mm.midiInReset(hin)
        for h in hdrs:
            mm.midiInUnprepareHeader(hin, C.byref(h), C.sizeof(h))
        mm.midiInClose(hin)
        mm.midiOutClose(hout)
        print("已恢复 Live 模式")


if __name__ == "__main__":
    main()
