"""生成 Nomi 样机的可打印零件（STL）。

    pip install manifold3d numpy trimesh
    python make_shell.py            # 默认放大到 115%，输出到 stl/
    python make_shell.py 1.0        # 1:1（现成模块会很挤）

坐标：X 向右，Y 向前（脸的方向），Z 向上，单位毫米。外壳尺寸随比例 K 缩放；
买来的零件（轮子、电机、舵机、树莓派的孔位）是实际尺寸，不缩放。
"""
import math
import os
import sys
import numpy as np
import trimesh
from manifold3d import Manifold, CrossSection

K = float(sys.argv[1]) if len(sys.argv) > 1 else 1.15
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stl")
WALL = 2.0                       # 壁厚
SEG = 360                        # 圆周分段（v1.9.4：96 → 360。96 段时外壳上一条条约 4.5 mm 宽的平面，商家看模型说“有锯齿”）
FINE_SEG = 720                   # 13 镜片、14 遮光罩用的圆周分段（v1.9.3）：96 段时每段约 4.5 mm 宽的平面，透明抛光件上看得出一条条棱
# 配合间隙（每边）：两个零件套在一起、滑动、转动，或者买来的零件塞进打印件里，都留这么多。
# 打印商家要求至少 0.3 mm（尼龙 ±0.2–0.3，光固化 ±0.1–0.2），0.3 是能装上的前提下最紧的值。
FIT = 0.3


# 螺丝孔（v1.9.4 起）：不再在树脂上直接攻牙（光固化树脂脆，攻出来的牙拧几次就花），改成预埋 M2 铜螺母（牙套）：
# 买“M2 × 3 × 3.2 滚花铜螺母”（内牙 M2、外径 3.2、长 3），用 AB 胶 / 环氧胶粘进 Ø3.3 × 3.5 深的孔，螺母端面和孔口齐平。
# 孔口在螺丝拧进来的那一面；孔底往里再接一段 Ø2.4 的过孔，给螺丝尖留地方。
# 树脂件不能用热熔（烙铁）压螺母：树脂受热不软化，只会烫裂；尼龙 / FDM 件才能热熔。
INSERT_R, INSERT_DEPTH = 1.65, 3.5          # 铜螺母孔：Ø3.3，深 3.5（螺母长 3，底下留 0.5 存胶）
SCREW_CLEAR_R = 1.2                          # 孔底往里接的过孔 Ø2.4


def insert_hole(axis, p, sign, depth_through):
    """铜螺母孔 + 后面的过孔。axis 'x'/'y'/'z'；p 是孔口中心（在零件表面上）；sign=+1 表示从孔口往坐标正方向钻进去。
    depth_through：从孔口算起，过孔一直打到多深。"""
    x, y, z = p
    a0, a1 = sorted((0.0, sign * INSERT_DEPTH))
    b0, b1 = sorted((sign * (INSERT_DEPTH - 0.01), sign * depth_through))
    e0, e1 = sorted((-sign * 1.0, 0.0))          # 孔口外面多切 1，不和表面共面
    r1, r2 = hole(INSERT_R, 32), hole(SCREW_CLEAR_R, 24)
    if axis == 'z':
        return cyl_z(r1, z + min(a0, e0), z + max(a1, e1), x, y, 32) + cyl_z(r2, z + b0, z + b1, x, y, 24)
    if axis == 'y':
        return cyl_y(r1, y + min(a0, e0), y + max(a1, e1), x, z, 32) + cyl_y(r2, y + b0, y + b1, x, z, 24)
    return cyl_x(r1, x + min(a0, e0), x + max(a1, e1), y, z, 32) + cyl_x(r2, x + b0, x + b1, y, z, 24)
# 底盘固定：三颗 M2 螺丝从底下穿过底盘，拧进外壳内壁底部的三根螺丝柱（柱里粘 M2 铜螺母）。
# 位置用程序在一圈里扫过：避开轮子、电机、骨架、USB 滑门和它推开的范围、悬崖传感器和模块板、滑垫、充电板垫块。
BASE_SCREWS = (90, 220, 320)      # 角度：从 +X 逆时针（90 = 正前方）
BASE_SCREW_R = 26.5               # 离中心
BOSS_H = 5.0                      # 螺丝柱高（从底盘上表面往上）


def hole(r, seg):
    """圆孔是用 seg 段直线拼的。按“外切”算半径，让每段直线的中点也在 r 上，孔不会比标称尺寸小。"""
    return r / math.cos(math.pi / seg)

# 外壳轮廓（和 3D 模型、尺寸图是同一个公式）
YC, RB, BL, BU, Y0, YCAP, YTOP = 60, 62, 56, 68, 6, 119, 128


def prof(h):
    """离地 h（已乘比例）处的外半径。"""
    y = h / K
    t = min(1.0, abs(y - YC) / (BL if y < YC else BU))
    return K * (RB * (1 - t ** 3) ** (1 / 3) if y < YC else RB * math.sqrt(max(0.0, 1 - t * t)))


# 内壁：沿壳面的法向往里收 WALL（之前是沿半径收，底部和顶部壳面很斜，垂直于壳面只剩 0.4–1 mm）。
# 最底下按法向收会把底口收得太小，所以底口保持原来的半径 R_OPEN（底盘照样放得进去），
# 这一段变成一圈 2 mm 宽的实心平底，往上再接法向等厚的内壁。
R_OPEN = None
_IN_H = _IN_R = None


def _inner_table():
    global _IN_H, _IN_R, R_OPEN
    hs = np.linspace(4.05 * K, 127.9 * K, 6000)
    r = np.array([prof(h) for h in hs])
    dr = np.gradient(r, hs)
    n = np.sqrt(1 + dr * dr)
    _IN_R, _IN_H = r - WALL / n, hs + WALL * dr / n          # 外壁点沿法向往里挪 WALL
    R_OPEN = prof(Y0 * K) - WALL


def inner_off(h):
    """外壁沿法向往里 WALL 的那条曲线在离地 h 处的半径（不管底口）。"""
    if _IN_H is None:
        _inner_table()
    return float(np.interp(h, _IN_H, _IN_R))


def inner_r(h):
    """离地 h 处的内壁半径：垂直于壳面处处 WALL 厚，底口不小于 R_OPEN。"""
    v = inner_off(h)
    return max(R_OPEN, v)


# 表情窗（前壳正面）：左右各 WIN_A 弧度，离地 WIN_Z0F..WIN_Z1F（未缩放），和 3D 模型一样四角大圆弧：
# 角度方向圆角 WIN_RA 弧度、高度方向 WIN_RH（未缩放），左右两头接近半圆。窗里嵌一片打印的弧面镜片，见 lens()
WIN_A, WIN_Z0F, WIN_Z1F = 0.781, 59.19, 94.81
WIN_RA, WIN_RH = 0.2625, 16.6

# 实际零件尺寸（不缩放）
# 轮子（v1.4）：淘宝现成的“N20 减速电机 + D 字轴橡胶轮 + 支架”套装，轮胎外径 43、宽 19，3 mm D 孔直接套电机轴。
# 电机的减速箱有一截缩在轮胎里：减速箱正面离轮胎内侧面 WHEEL_INSET（按商品图估的，到货用卡尺量一下改这里再重新生成）。
WHEEL_D, WHEEL_W = 43.0, 19.0
WHEEL_INSET = 5.0
MOTOR_L = 25.5                   # N20 减速箱 9 + 电机 15 + 尾部端子 1.5
# 底部接口（夹座、充电座、机器人共用，买来的零件，不缩放）：
#   机器人底面：DIN988 锰钢垫片 17 × 24 × 1（现货，能被磁铁吸），中间一块 Ø16 × 1.6 的四环触点板（嘉立创打样，沉金）
#   座子凸台：6 颗 Ø6 × 3 钕铁硼圆片磁铁排成一圈（现货）。v1.2 之前用 Ø26 / Ø18 × 3 环形磁铁和 Ø27 / Ø17 × 0.8 钢环，都没现货
#   整块环形磁铁的原方案留档（以后定型可定做）：问答/设计备忘/磁吸接口_整块环形磁铁方案.md（私有仓库）
MAG_D, MAG_T, MAG_R = 6.0, 3.0, 10.0
MAG_ANG = (22.5, 67.5, 112.5, 157.5, 202.5, 337.5)   # 避开 270° 方向：那边是离中心 6.2 的 GND 弹针
#   座子凸台中间插 Ø1.5 × 8 的弹簧顶针
#   四根针分在四个方向：中心 VBUS、3.2 D+、4.7 D−、6.2 GND（离中心的距离，mm）。触点板：中心圆点 Ø2，三圈环宽 0.8。
#   v1.2 从 3.4 / 5.4 / 7.3 改过来：最外圈弹针孔离环形磁铁坑原来只有 0.35 mm，现在 1.45；中心孔和第一圈孔之间 1.1
PINS_USB = ((0.0, 0), (3.2, 90), (4.7, 180), (6.2, 270))
PINS_POWER = ((0.0, 0), (6.2, 270))       # 地面充电座只要 VBUS 和 GND
AXLE_Z = WHEEL_D / 2             # 轮轴离地
WHEEL_X = 41 * K                 # 轮子中心到机身中心
# 滑垫：四个 Ø5。后面一对在 x = ±24.5、y = −14，中间留一条约 44 宽的空道：倒车上充电座时从接口台两边走过去。
# 前面一对（v1.5）挪到 x = ±19、y = +20：整机重心在轮轴前面约 3 mm，静止时压在前面这对滑垫上，
# 离轮轴越远，机身往前点头越少（14 → 20：4.1° → 2.9°），刹车和下坡也更不容易往前翻。前面这对到停稳都不会经过接口台。
PAD_R = 2.5
# 滑垫底下是半球形圆头（v1.9.7）：最低点还在离地 1.0（和原来平底一样，机身点头角度、充电座高度都不变），
# 原来平底圆柱一圈直角边碰到地毯线圈、电线、地板接缝会顶住、勾住；圆头碰到就顺着滑上去。圆头整个在原来的圆柱里面，不会多碰任何东西。


def pad(x, y, top):
    """一个滑垫：Ø(2·PAD_R) 圆柱 + 底下半球，最低点离地 1.0，顶到 top。"""
    prof = [(0.0, 1.0)] + [(PAD_R * math.sin(t), 1.0 + PAD_R - PAD_R * math.cos(t)) for t in np.linspace(0.08, math.pi / 2, 20)] \
        + [(PAD_R, top), (0.0, top)]
    return revolve(prof, 64).translate([x, y, 0])
PADS = [(sx * 19.0, 20.0) for sx in (1, -1)] + [(sx * 24.5, -14.0) for sx in (1, -1)]
# 三个悬崖传感器探头的位置（× 比例）：前面两个，后面一个。后面那个 v1.3 是 (9, −17)，v1.4 挪到 (7, −16.35)
CLIFF = ((-11, 15), (11, 15), (7, -16.35))
# 回充红外接收头：后壳上左右各一个（VS1838B，Ø5 圆头），离地 30 × 比例，偏离正后方 ±0.55 弧度
IR_RX_Z, IR_RX_A = 30, 0.55
# 电源开关（v1.3）：底盘上一个 SS12D00 微型拨动开关，只控制 MOS 电子开关模块的触发脚，大电流走模块
SW_X, SW_Y = -17.5, -7.0
USB_DX = 1.0                     # 底部隐藏 USB-C 转接板（垫块）中心往 +x 偏多少

# 耳朵（v1.5，球窝式，和网页 3D 模型一样“插在顶盖里”）：
# · 耳朵根部是一个球（半径 EAR_RB），坐在顶盖上的球窝里，四周留 EAR_GAP。球心在顶盖外表面下 EAR_SINK（沿壳面法线），
#   顶盖的孔在外表面处比球小一点，球从下面塞进去就卡住、拔不出来；下面再用一个托碗 ear_cup() 托住（粘在顶盖里面）。
# · 耳朵沿壳面法线竖着（往外张约 25°），绕“沿壳面的左右切线”前后摆 ±EAR_SWING。球绕自己的球心转，
#   耳朵胶囊根部缩颈，给摆到端点的过渡段留空间。顶盖孔沿和托碗仍用同一个球心。
# · 耳朵下面伸出一根拨杆，舵机摇臂通过一根 1 mm 钢丝（两头 Z 形弯）推它。拨杆孔离球心 EAR_LEVER，摇臂孔离轴心 EAR_RH，
#   所以舵机转 ±asin(EAR_LEVER / EAR_RH · sin 20°) ≈ ±41°，耳朵摆 ±20°。
# 舵机用 3.7 g 小舵机：轴沿左右方向，机身朝里平躺在最上层搁板上。
# 买之前确认的外形上限：机身长 ≤ 21（不含安装耳，安装耳总长 ≤ 28）、宽 ≤ 9、高（底面到顶面，不含输出轴）≤ 19。
EAR_X = 19.6 * K                  # 耳朵根部在顶盖外表面上的位置离中线（水平量）。v1.9 从 21 × K 往里收 1.6：
                                  # 托碗最外缘原来离中心 32.8，比外壳顶口（内半径 31.5）大，装好耳朵和托碗的顶盖放不进去；现在 31.2
EAR_RB, EAR_R = 8.5, 6 * K        # 根部球半径、耳朵胶囊半径（Ø13.8，和 3D 模型一样）
EAR_SINK, EAR_GAP = 3.0, 0.3      # 球心在外表面下多深、球和孔之间的缝
EAR_H = 23.6                      # 胶囊圆柱段顶端离球心（沿法线），顶上再加半球：耳朵露出顶盖约 27.5
EAR_SWING = 20.0                  # 耳朵前后摆 ±20°（更大胶囊会碰到孔边）
EAR_LEVER = 11.5                  # 拨杆上钢丝孔离球心
CUP_T = 1.6                       # 托碗壁厚
SV_L, SV_W, SV_H = 21.0, 9.0, 19.0
SV_SHAFT = 5.0                    # 输出轴离机身一头
SV_TOP = 4.0                      # 顶面到摇臂外表面：输出轴 + 摇臂
EAR_RH = 6.0                      # 摇臂上钢丝孔离轴心（小舵机摇臂的孔一般在 5–9）
EAR_LINK = 8.0                    # 钢丝连杆长（竖直）
MIC_Y = -16.0                     # 顶盖上麦克风收音孔中心（在耳朵中间偏后）
_EARF = {}


def ear_frame(s=1):
    """右耳 s = 1 / 左耳 s = −1：返回 (球心 C, 壳面法线 n, 左右切线 t, 法线和竖直方向的夹角 a)。"""
    if s not in _EARF:
        hs = np.linspace(YCAP * K, YTOP * K, 20000)
        rr = np.array([prof(h) for h in hs])
        zs = lambda r: float(np.interp(-r, -rr, hs))
        z0 = zs(EAR_X)
        a = math.atan(-(zs(EAR_X + 0.05) - zs(EAR_X - 0.05)) / 0.1)
        n = np.array([s * math.sin(a), 0.0, math.cos(a)])
        t = np.array([s * math.cos(a), 0.0, -math.sin(a)])
        _EARF[s] = (np.array([s * EAR_X, 0.0, z0]) - EAR_SINK * n, n, t, a)
    return _EARF[s]


def ear_place(m, s=1, th=0.0):
    """把耳朵局部坐标（球心是原点，z 沿法线，x 沿左右切线）里的零件放到机身上；th 是前后摆角（度）。"""
    C, n, t, a = ear_frame(s)
    return m.rotate([th, 0, 0]).rotate([0, s * math.degrees(a), 0]).translate(list(C))


def ear_mount():
    """舵机放哪：钢丝孔（拨杆端）在 E0 = C − EAR_LEVER·n，摇臂钢丝孔在它正下方 EAR_LINK，舵机轴再往下 EAR_RH。
    返回 (摇臂外表面离中线 x, 舵机轴高, 最上层搁板顶面, 拨杆钢丝孔位置 E0)。"""
    C, n, t, a = ear_frame(1)
    E0 = C - EAR_LEVER * n
    axis = E0[2] - EAR_LINK - EAR_RH
    # 摇臂外表面放在钢丝孔外面 2 mm；两只舵机机身朝里，最里端至少离中线 0.75（两只不打架），不够就再往外挪，钢丝斜一点也能推
    svx = max(E0[0] + 2.0, SV_TOP + SV_H + 0.75)
    return svx, axis, axis - SV_W / 2, E0


def box(x0, x1, y0, y1, z0, z1):
    return Manifold.cube([x1 - x0, y1 - y0, z1 - z0]).translate([x0, y0, z0])


def segs(r, seg):
    """大圆柱自动加密（v1.9.4）：每段弦长不超过 0.8 mm，小孔照用给的段数。"""
    return max(seg, int(math.ceil(2 * math.pi * r / 0.8)))


def cyl_z(r, z0, z1, x=0, y=0, seg=48):
    return Manifold.cylinder(z1 - z0, r, r, segs(r, seg)).translate([x, y, z0])


def cyl_y(r, y0, y1, x=0, z=0, seg=48):
    return Manifold.cylinder(y1 - y0, r, r, segs(r, seg)).rotate([-90, 0, 0]).translate([x, y0, z])


def cyl_x(r, x0, x1, y=0, z=0, seg=48):
    return Manifold.cylinder(x1 - x0, r, r, segs(r, seg)).rotate([0, 90, 0]).translate([x0, y, z])


def ccw(points):
    """多边形统一成逆时针，否则建模库会把它当成空的。"""
    pts = [(float(x), float(y)) for x, y in points]
    area = sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1] for i in range(len(pts)))
    return pts if area > 0 else pts[::-1]


def revolve(points, seg=None):
    """points：(半径, 高度) 的闭合多边形，绕 Z 轴转一圈。"""
    return Manifold.revolve(CrossSection([ccw(points)]), seg or SEG)


def shell_outer_profile():
    """底部收口的曲率较大，加密轴向采样以减小环向棱线。"""
    heights = np.linspace(Y0 * K, YCAP * K, 90)
    outer = []
    for lo, hi in zip(heights[:-1], heights[1:]):
        subdivisions = 8 if lo < 35 * K else 1
        outer.extend((prof(h), h) for h in np.linspace(lo, hi, subdivisions, endpoint=False))
    outer.append((prof(heights[-1]), heights[-1]))
    return outer


def shell_envelope():
    """用于裁剪外壳附件，裁面和实际外壁使用同一组采样点。"""
    return revolve([(0.01, Y0 * K)] + shell_outer_profile() + [(0.01, YCAP * K)])


def shell_body():
    """离地 Y0..YCAP 的空心壳体，上下都开口。"""
    his = np.linspace(Y0 * K, YCAP * K, 240)                   # 内壁底部有个拐点，取密一点
    inner = [(inner_r(h), h) for h in his[::-1]]
    return revolve(shell_outer_profile() + inner)


def sector(a0, a1, r0, r1, z0, z1, n=24):
    """俯视的扇环（角度从正前方 +Y 起算，向 +X 为正），拉伸成柱。"""
    pts = [(r1 * math.sin(a), r1 * math.cos(a)) for a in np.linspace(a0, a1, n)]
    pts += [(r0 * math.sin(a), r0 * math.cos(a)) for a in np.linspace(a1, a0, n)]
    return Manifold.extrude(CrossSection([ccw(pts)]), z1 - z0).translate([0, 0, z0])


def win_prism(d, r_ref, r0=30 * K, r1=80 * K, nc=48, nr=36):
    """表情窗形状的立体：在（角度 a，高度 h）平面里画圆角矩形，沿半径从 r0 拉到 r1。
    d 是四周等距外扩的距离（mm，负数是内缩）：把角度乘 r_ref 换成弧长，在（弧长，高度）平面里沿法向偏移 d，
    圆角处也处处是 d（不是简单地把两个圆角半径各加 d）。"""
    hc = (WIN_Z0F + WIN_Z1F) / 2 * K
    A, HH = WIN_A, (WIN_Z1F - WIN_Z0F) / 2 * K
    RA, RH = WIN_RA, WIN_RH * K
    ca, ch = A - RA, HH - RH
    pts = []
    for sa, sh, t0 in ((1, 1, 0.0), (-1, 1, 90.0), (-1, -1, 180.0), (1, -1, 270.0)):
        for t in np.linspace(math.radians(t0), math.radians(t0 + 90), nc + 1):
            pts.append((sa * ca + RA * math.cos(t), hc + sh * ch + RH * math.sin(t)))
    # 直边细分（直边在三维里是弧线，要多分几段）
    full = []
    m = len(pts)
    for i in range(m):
        p, q = pts[i], pts[(i + 1) % m]
        seg = max(1, int(math.ceil(max(abs(q[0] - p[0]) / 0.02, abs(q[1] - p[1]) / 1.5))))
        for k in range(seg):
            f = k / seg
            full.append((p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f))
    if d:
        P = np.array([(a * r_ref, h) for a, h in full])
        T = np.roll(P, -1, 0) - np.roll(P, 1, 0)                  # 逆时针走，外法向 = 切向右转 90°
        N = np.stack([T[:, 1], -T[:, 0]], 1)
        N /= np.linalg.norm(N, axis=1, keepdims=True)
        P = P + d * N
        full = [(x / r_ref, h) for x, h in P]
    # v1.9.3：侧面沿半径分成 nr 圈。原来只有内外两圈，圆角处相邻两条径向线不在一个平面上（角度、高度都变），
    # 一块 r0..r1 的长四边形被斜着折成两个三角形，切出来的窗口边、镜片边、遮光罩的槽边在圆角处是一排小锯齿
    n = len(full)
    rs = np.linspace(r0, r1, nr)
    V = [(r * math.sin(a), r * math.cos(a), h) for r in rs for a, h in full]
    c0, c1 = len(V), len(V) + 1
    V += [(0.0, r0, hc), (0.0, r1, hc)]
    F = []
    for k in range(nr - 1):
        for i in range(n):
            j = (i + 1) % n
            a, b = k * n, (k + 1) * n
            F += [(a + i, a + j, b + j), (a + i, b + j, b + i)]
    last = (nr - 1) * n
    for i in range(n):
        j = (i + 1) % n
        F += [(c0, j, i), (c1, last + i, last + j)]
    tm = trimesh.Trimesh(np.array(V), np.array(F), process=True)
    trimesh.repair.fix_normals(tm)
    assert tm.is_volume, "win_prism 不封闭"
    from manifold3d import Mesh
    return Manifold(Mesh(vert_properties=np.asarray(tm.vertices, np.float32), tri_verts=np.asarray(tm.faces, np.uint32)))


CAM_SINK = 1.3                     # 沉台深（沿法线，从光轴穿出点量）：盖片厚 1，中心再低 0.3
CAM_HOLE_R = 7.2                   # 镜头孔半径（沿光轴的通孔）；沉台 Ø16.6，盖片托在两者之间 1.1 mm 宽的一圈上
CAM_GAP = 1.2                      # 镜头座正面离盖片背面（沿光轴、在中心量）：盖片和光轴斜 12.8°，0.5 会顶到盖片，至少 1.0


CAM_HOLDER = 8.0                   # 摄像头模组的方形镜头座边长（买的时候看：8 × 8，±0.3）
CAM_BARREL = 2.5                   # 镜头筒伸出方形镜头座顶面的最大长度
CAM_LEDGE_R = 7.0                  # 盖片背面托台的内半径（盖片 Ø16，托住外圈 1 mm）
CAM_SOCKET_R = 11.0                # 摄像头座裙边外半径（Ø22）；cam_socket() 和遮光罩的让位 cam_keepout() 都用这一个数
CAM_LEDGE = CAM_GAP + CAM_BARREL   # 镜头座顶面（顶在摄像头座的挡边上）离盖片背面多远（沿光轴、中心处）


def cam_frame():
    """摄像头局部坐标的变换：原点在光轴和盖片背面的交点 C，z 沿光轴朝外。返回一个把局部零件放到位的函数。"""
    p, n = cam_seat()
    ax = np.array([0, math.sin(math.radians(61)), math.cos(math.radians(61))])
    c = p - CAM_SINK * n / float(np.dot(ax, n))                   # 沿光轴走到盖片背面
    return lambda m: m.rotate([-(90 - 29), 0, 0]).translate(list(c))


def cam_opening():
    """盖片沉台（沿壳面法线，Ø16.6、深 CAM_SINK）+ 沉台口 45° 倒角（120° 广角最边上的光线不擦到棱）。"""
    p_, n_ = cam_seat()
    rot = [-(90 - math.degrees(math.atan2(n_[2], n_[1]))), 0, 0]
    seat = Manifold.cylinder(12, hole(8 + FIT, 64), hole(8 + FIT, 64), 64).translate([0, 0, -CAM_SINK]).rotate(rot)
    bevel = Manifold.cylinder(3.0, hole(8 + FIT, 64), hole(8 + FIT, 64) + 3.0, 64).translate([0, 0, -(CAM_SINK - 1.0) - 0.6]).rotate(rot)
    return seat.translate(list(p_))   # v1.4：去掉沉台口倒角（锥孔在盖片背面以里已经让开了 120° 视野，倒角只会在弧面上多露一圈斜坡）


def cam_socket():
    """前壳里面的摄像头座（v1.3）：
    · 方孔 8.6 × 8.6、深 5：摄像头模组的方形镜头座从里面插进去，自动对准光轴（上仰 29°）；
    · 方孔前端一圈 1 mm 的挡边：镜头座顶面顶到这里就到位（离盖片背面 CAM_LEDGE），镜头筒从中间 Ø8.2 的孔伸出去；
    · 挡边往外是 60° 张开的锥孔（120° 广角全视野不被挡），外面一圈裙边（外 Ø22）一直连到壳壁上，从外面看就是一个整圆的窗口。
    摄像头板子（25 × 24）贴在方孔后端，板边用 B-7000 粘住。返回 (实体, 要挖掉的部分)。"""
    place = cam_frame()
    w = CAM_HOLDER / 2 + FIT
    solid = cyl_z(CAM_SOCKET_R, -CAM_LEDGE, 6, seg=64) + box(-w - 1.6, w + 1.6, -w - 1.6, w + 1.6, -CAM_LEDGE - 5, -CAM_LEDGE + 1)
    # 挡边往外是一个按 60° 半角张开的锥孔：镜头筒不管伸出多长（0–2.5），120° 视野边上的光线都碰不到孔壁
    r0 = 4.1 + 0.3
    cone = Manifold.cylinder(CAM_LEDGE + 4, r0, r0 + math.tan(math.radians(62)) * (CAM_LEDGE + 4), 64).translate([0, 0, -CAM_LEDGE + 1 - 0.01])
    cut = cone + cyl_z(CAM_HOLE_R, -CAM_LEDGE + 1, 30, seg=64) + cyl_z(4.1, -CAM_LEDGE - 1, -CAM_LEDGE + 2, seg=48) \
        + box(-w, w, -w, w, -CAM_LEDGE - 6, -CAM_LEDGE)
    # 锥孔和镜头孔只开到盖片背面为止（盖片背面那个斜平面以里）；再往外只留 Ø16.6 的盖片沉台，
    # 否则锥孔会穿出前额弧面，在盖片四周切出一圈碗形斜坡（下半边最宽 5 mm），看起来不是“刚好贴合”
    p_, n_ = cam_seat()
    rot = [-(90 - math.degrees(math.atan2(n_[2], n_[1]))), 0, 0]
    inner = Manifold.cylinder(60, 40, 40, 320).translate([0, 0, -60 - CAM_SINK + 0.01]).rotate(rot).translate(list(p_))
    # 盖片背面留一圈托台：沿壳面法线，半径 CAM_LEDGE_R 到 8.4、厚 1，锥孔不切这一圈，盖片四周都有东西托着
    ledge = (Manifold.cylinder(1.0, 8.4, 8.4, 64) - Manifold.cylinder(3, CAM_LEDGE_R, CAM_LEDGE_R, 64).translate([0, 0, -1])) \
        .translate([0, 0, -CAM_SINK - 1.0]).rotate(rot).translate(list(p_))
    # 锥孔也不许穿出外表面：前额往下弯，盖片背面以下那段锥孔会在弧面上切出一道月牙槽，所以离外表面至少留 0.8
    core = revolve([(0.01, Y0 * K)] + [(prof(h) - 0.8, h) for h in np.linspace(Y0 * K, YCAP * K, 240)] + [(0.01, YCAP * K)])
    return place(solid), ((place(cut) ^ inner) ^ core) - ledge


def cam_seat():
    """摄像头光轴（离地 93 × 比例处起、上仰 29°）穿出外壳的那一点 p，和那里的壳面外法线 n（在 YZ 平面里）。"""
    ax = np.array([0, math.sin(math.radians(61)), math.cos(math.radians(61))])
    o = np.array([0, 18 * K, 93 * K])
    d = 0.0
    while math.hypot(*(o + d * ax)[:2]) < prof((o + d * ax)[2]):
        d += 0.01
    p = o + d * ax
    dr = (prof(p[2] + 0.05) - prof(p[2] - 0.05)) / 0.1
    n = np.array([0.0, 1.0, -dr])
    return p, n / np.linalg.norm(n)


def cutters():
    """外壳上所有的开口。"""
    c = []
    # 轮舱：轮子从两侧下方露出
    for s in (1, -1):
        c.append(box(min(s * (WHEEL_X - WHEEL_W / 2 - 2), s * (WHEEL_X + WHEEL_W / 2 + 4)), max(s * (WHEEL_X - WHEEL_W / 2 - 2), s * (WHEEL_X + WHEEL_W / 2 + 4)),
                     -WHEEL_D / 2 - 3, WHEEL_D / 2 + 3, -1, AXLE_Z * 2 + 3))
    # 表情窗：四角大圆弧的圆角矩形，见 win_prism()
    c.append(win_prism(0.0, 1.0))
    # 摄像头孔：离地 104，朝前上方 29°
    cam = Manifold.cylinder(40 * K, CAM_HOLE_R, CAM_HOLE_R, 48).translate([0, 0, 20 * K]).rotate([-(90 - 29), 0, 0])   # v1.3：Ø13.6 → Ø14.4，镜头往里缩了 1 mm，120° 视野边缘不被孔壁挡
    c.append(cam.translate([0, 18 * K, 93 * K]))
    # 摄像头盖片沉台（v1.3 改）：光轴穿出外壳的那一点，沿【壳面法线】往里铣一个 Ø16.6、深 1.3 mm 的平底台，
    # 放一片 Ø16 × 1 的平面盖片。前额是外凸的弧面：盖片中心比壳面低 0.3，四周比壳面高约 0.3（和 3D 模型里盖片 + 指示灯圈
    # 微微凸起的样子一样）；托台下面还剩 1 mm 以上的壁。
    # v1.2 是沿光轴铣的：壳面在这里朝上仰 41.8°、光轴只仰 29°，平盖片一边会翘出壳面 3.3 mm、托台还会切穿。
    # 摄像头本身照样上仰 29°，在盖片后面斜着看出去（见 cam_seat()）
    c.append(cam_opening())
    # 避障传感器（ToF）窗口另外做，见 tof_window()
    # 出音孔：背面一片 Ø3 的小孔
    for gz in np.arange(69, 101, 6.0):
        for gx in np.arange(-21, 22, 6.0):
            if (gx / 24) ** 2 + ((gz - 84) / 19) ** 2 < 1:
                c.append(cyl_y(1.5, -80 * K, -30 * K, gx * K, gz * K, 12))
    # 回充红外接收头的孔：Ø5 + 间隙，沿半径方向，VS1838B 的圆头从里面塞进来，热熔胶固定
    for s_ in (1, -1):
        a = math.pi + s_ * IR_RX_A
        c.append(cyl_y(hole(2.5 + FIT, 24), 30 * K, 90 * K, 0, IR_RX_Z * K, 24).rotate([0, 0, -math.degrees(a)]))
    # 隐藏 USB-C 的窗口：底部后缘，平时被壳内侧的旋转滑门挡住，见 usb_door()
    c.append(sector(math.pi - DOOR_WIN, math.pi + DOOR_WIN, 20 * K, 80 * K, WIN_Z0 * K, WIN_Z1 * K))
    out = c[0]
    for m in c[1:]:
        out = out + m
    return out


# 隐藏 USB-C 滑门（样机版）：一片顺着壳内壁弯的弧形门，夹在上下两道带内唇的导轨之间，绕机身竖轴滑动。
# 门上的拨片从窗口里露出来，用指甲往右一推就滑开 0.45 弧度；拨片碰到窗口两边就是两头的限位。
# 量产版把门做在壳外侧、和壳面平齐（见 3D 模型），样机打印做不了那么薄，所以放在内侧，关上时比外壳凹进 2 mm。
WIN_Z0, WIN_Z1 = 10.0, 17.0       # 窗口上下（未缩放的离地高度）；再往下导轨会碰到底盘
DOOR_WIN = 0.25                   # 窗口半宽（弧度）
DOOR_HALF = 0.33                  # 门的半宽（弧度），比窗口宽，关上时四周都盖住
DOOR_OPEN = 0.45                  # 滑开的角度
DOOR_T = 2.6                      # 门厚（沿半径）。壁在这里很斜：垂直于门板量约 1.1–1.7 mm（v1.1 是 1.5，只有 0.7）
DOOR_T_LOW, DOOR_Z_LOW = 3.8, 11.9 # 门最下沿（充电板下面，没东西挡）再加厚，免得成一道斜刃


def door_t(h):
    """门在离地 h 处沿半径的厚度：下沿 DOOR_T_LOW，往上 0.6 mm 过渡到 DOOR_T。"""
    if h <= DOOR_Z_LOW:
        return DOOR_T_LOW
    if h >= DOOR_Z_LOW + 0.6:
        return DOOR_T
    return DOOR_T_LOW + (DOOR_T - DOOR_T_LOW) * (h - DOOR_Z_LOW) / 0.6




def nfit(z0, z1):
    """壳壁是斜的：沿半径方向留 FIT，垂直于壁面的实际间隙只有 FIT × cos(倾角)。
    按 z0..z1 这一段最斜的地方放大，保证垂直于壁面也有 FIT。"""
    dh = 0.05
    worst = max(abs(inner_r(h + dh) - inner_r(h - dh)) / (2 * dh) for h in np.linspace(z0, z1, 40))   # 门贴着的是内壁，按内壁的斜度算
    facet = prof(z1) * (1 - math.cos(math.pi / SEG))                # 圆周分成 SEG 段平面，平面中间比圆凹进去这么多
    hs = np.linspace(Y0 * K, YCAP * K, 240)                          # 内壁的取样点（和 shell_body 一样），点之间是直线
    zs = np.linspace(z0, z1, 200)
    chord = max(abs(np.interp(zs, hs, [inner_r(h) for h in hs]) - np.array([inner_r(z) for z in zs])))
    return FIT * math.sqrt(1 + worst * worst) + 2 * facet + chord


def band(z0, z1, r_out, r_in, n=30, seg=None):
    """贴着外壳内壁的一圈带子：半径从 内壁+r_out 到 内壁-r_in，高度 z0..z1（已乘比例）。"""
    hs = np.linspace(z0, z1, n)
    return revolve([(inner_r(h) + r_out, h) for h in hs] + [(max(inner_r(h) - r_in, 0.5), h) for h in hs[::-1]], seg)


def door_rails():
    """后壳内侧的上下两道导轨，L 形：一条贴壁的托条 + 一道内唇，门的上下沿卡在里面。"""
    a0, a1 = math.pi - DOOR_HALF - 0.07, math.pi + DOOR_HALF + DOOR_OPEN + 0.07
    lo0, lo1 = (WIN_Z0 - 1.6) * K, (WIN_Z0 - 0.6) * K           # 门下沿在 WIN_Z0 - 0.6 附近
    hi0, hi1 = (WIN_Z1 + 0.6) * K, (WIN_Z1 + 1.6) * K
    dz0, dz1 = lo1 + FIT, hi0 - FIT                              # 门的上下沿
    g = nfit(dz0, dz1)                                           # 门和壳壁、门和内唇的间隙（沿半径）
    # 内唇做成等半径的一圈：壳在这里很斜，跟着壳面走的唇会顶到门。唇比门的内表面再往里 FIT，压住门沿 0.6 mm
    # 内唇半径：取唇和门重叠那一段里，门内表面最靠里的地方，再往里 g
    door_in = lambda za, zb: min(inner_r(h) - g - door_t(h) for h in np.linspace(za, zb, 25))
    r1l = door_in(dz0, dz0 + 0.6) - g
    r1u = door_in(dz1 - 0.6, dz1) - g
    # 托条：贴壁的一条，往里伸到内唇里 0.6，和内唇连成一体
    rails = band(lo0 - 1.2, lo0, 0.5, max(DOOR_T + 1.6, inner_r(lo0) - (r1l - 1.2) + 0.6)) \
        + band(hi1, hi1 + 1.2, 0.5, max(DOOR_T + 4, inner_r(hi1 + 1.2) - (r1u - 1.2) + 0.6))
    for za, zb, r1 in ((lo0 - 0.6, dz0 + 0.6, r1l), (dz1 - 0.6, hi1 + 0.6, r1u)):
        rails = rails + (cyl_z(r1, za, zb, seg=SEG) - cyl_z(r1 - 1.2, za - 1, zb + 1, seg=SEG))
    rails = rails ^ sector(a0, a1, 1, 200, 0, 60 * K, 48)
    # 壁加厚以后下托条落到了底盘上方：让开底盘（半径 R_OPEN、到底盘上表面再加 FIT）
    inner_r(Y0 * K)
    return rails - cyl_z(R_OPEN + 0.5, Y0 * K - 1, Y0 * K + 2.5 + FIT, seg=SEG)   # 半径多 0.5，切口不和底口内壁重合


def _door_z():
    return (WIN_Z0 - 0.6) * K + FIT, (WIN_Z1 + 0.6) * K - FIT


def door_path():
    """滑门本体绕竖轴转一整圈扫过的地方（四周再放 FIT），用来给后面两根底盘螺丝柱的筋让位。"""
    z0, z1 = _door_z()
    g = nfit(z0, z1)
    hs = np.linspace(z0 - FIT, z1 + FIT, 40)
    return revolve([(inner_r(h) + 0.5, h) for h in hs] + [(inner_r(h) - g - door_t(min(max(h, z0), z1)) - FIT, h) for h in hs[::-1]])


def _knob(e=0.0, floor_gap=0.0):
    """拨片（门在关闭位置）：端面在壳面下 0.3，往里伸进门板 1.0（沿半径量）。e：四周放大（给门上的插槽用）。
    v1.9.1：壳壁在这里很斜（斜率 1.2–2.1），插槽底是斜面，沿半径多挖 e 只等于垂直于槽底 e / 2.4；
    槽底沿半径多挖 floor_gap × sqrt(1 + 斜率²)，单独控制槽底法向间隙和剩余壁厚。"""
    z0, z1 = _door_z()
    g = nfit(z0, z1)
    zk = (WIN_Z0 + WIN_Z1) / 2 * K
    sl = max(abs(inner_r(h + 0.05) - inner_r(h - 0.05)) / 0.1 for h in np.linspace(zk - 2.5 - e, zk + 2.5 + e, 30))
    da = 0.025 + e / (inner_r(zk) - g - DOOR_T)     # 按门板内表面的半径换算角度，侧边的缝也不小于 e
    return band(zk - 2.5 - e, zk + 2.5 + e, prof(zk) - inner_r(zk) - 0.3, g + 1.0 + floor_gap * math.sqrt(1 + sl * sl)) ^ sector(math.pi - 0.22 - da, math.pi - 0.22 + da, 1, 200, 0, 60 * K, 8)


USB_KNOB_GLUE_GAP = 0.32
USB_KNOB_FLOOR_GAP = 0.27


def usb_door():
    """滑门本体。门在关闭位置（居中对着正后方），门外侧插槽给拨片四周和槽底留胶。
    v1.8 以前拨片和门是一体的：拨片一离开窗口就卡在壳壁里，门根本推不进导轨。现在先把门从导轨一头转进去，再从窗口把拨片粘上。"""
    z0, z1 = _door_z()
    g = nfit(z0, z1)
    hs = np.linspace(z0, z1, 40)
    outer = [(inner_r(h) - g, h) for h in hs]
    inner = [(inner_r(h) - g - door_t(h), h) for h in hs[::-1]]
    d = revolve(outer + inner) ^ sector(math.pi - DOOR_HALF, math.pi + DOOR_HALF, 1, 200, 0, 60 * K, 48)
    return d - _knob(USB_KNOB_GLUE_GAP, USB_KNOB_FLOOR_GAP)


def usb_knob():
    """拨片（单独打印，米白）：门装进导轨以后，从窗口插进门上的小槽，B-7000 粘住。"""
    return _knob(0.0)


# 前后壳合缝螺丝耳的高度。v1.4 下面那对从离地 30 × 比例挪到 43 × 比例：轮子宽到 19 以后，轮子外侧面会顶到原来那对螺丝耳
# v1.9 下面那对再挪到 45.5 × 比例：腰部光带槽道改成整圈（经过两侧），螺丝耳要在槽道上沿（47.6）上面
SEAM_Z = (45.5 * K, 100 * K)


def seam_tabs(front):
    """前壳合缝处的螺丝耳（v1.9 起只有前壳有）：四颗 M2 × 8 从骨架立板后面穿过立板，拧进前壳耳朵里粘的 M2 铜螺母。
    v1.8 以前是 M2 × 14 从后壳耳朵穿过来：后壳装上以后螺丝头后面离壳壁只有 13.7 / 17.9 mm，螺丝和扳手都放不进去。
    现在先装前壳、后壳还没装，骨架后面是敞开的，随便拧；后壳靠底盘 2 颗螺丝和顶口两颗竖着的螺丝固定，见 top_ledges()。"""
    tabs, holes = [], []
    if not front:
        return tabs, holes
    for zz in SEAM_Z:
        for s in (1, -1):
            r = inner_r(zz)
            x0, x1 = sorted((s * (r - 9), s * (r + 0.5)))
            y0, y1 = (1.5, 7.5) if front else (-7.5, -1.5)   # v1.3：前后耳之间空 3 mm，骨架立板夹在中间，螺丝一起穿过
            tabs.append(box(x0, x1, y0, y1, zz - 4, zz + 4))
            holes.append(insert_hole('y', (s * (r - 5), y0, zz), 1, 9))   # 铜螺母从骨架那一面（y0）压进去
    return tabs, holes


# 顶口固定（v1.9）：前后壳在合缝两侧、离地约 120 处各有一块小搁板，后壳的叠在前壳的上面，一颗 M2 × 8 竖着从上往下
# 穿过后壳搁板（过孔）拧进前壳搁板（粘 M2 铜螺母）。顶盖没装的时候，螺丝刀从顶口直着伸进去就能拧到（螺丝离中心 29，顶口内半径 31.5）。
LEDGE_X = 29.0                     # 螺丝离中线
LEDGE_Z0 = 119.2                   # 前壳搁板底面（厚 5，粘铜螺母）；上面隔 FIT 是后壳搁板（厚 2.5，过孔）
LEDGE_TF, LEDGE_TB = 5.0, 2.5


def _inside_r(off):
    """壳内壁往里 off 的实心回转体（只用来裁搁板）。"""
    hs = np.linspace(Y0 * K, YCAP * K, 120)
    return revolve([(0.01, Y0 * K)] + [(inner_r(h) - off, h) for h in hs] + [(0.01, YCAP * K)])


def top_ledges(front):
    """顶口固定用的搁板：自己这半边连在壳壁上，越过合缝 3.5 mm 伸到对面那半边（那一截离对面壳壁留 FIT）。"""
    out = None
    z0, z1 = (LEDGE_Z0, LEDGE_Z0 + LEDGE_TF) if front else (LEDGE_Z0 + LEDGE_TF + FIT, LEDGE_Z0 + LEDGE_TF + FIT + LEDGE_TB)
    for s in (1, -1):
        xa, xb = sorted((s * (LEDGE_X - 3.5), s * 70))
        if front:
            own, other = box(xa, xb, 0, 8, z0, z1), box(xa, xb, -3.5, 0, z0, z1)
        else:
            own, other = box(xa, xb, -8, 0, z0, z1), box(xa, xb, 0, 3.5, z0, z1)
        L = (own ^ solid_inside_all()) + (other ^ _inside_r(FIT))
        if front:                                    # 前壳搁板：铜螺母从上面（螺丝进来的那面）压进去
            L = L - insert_hole('z', (s * LEDGE_X, 0, z1), -1, z1 - z0 + 1)
        else:
            L = L - cyl_z(hole(1.0 + FIT, 24), z0 - 1, z1 + 1, s * LEDGE_X, 0, 24)
        out = L if out is None else out + L
    return out


# ToF 避障窗口（VL53L1X）：窗口中心离地 22（随比例缩放），光轴上仰 10°。
# 传感器是买来的实际尺寸，不缩放，开口 8 × 4。v1.8 起外面不再放平盖片，改成齐平的曲面长条 tof_strip()；
# COVER_* 只用来定凸台的位置（沿用 v1.7 的位置，小板贴的地方不变）。
TOF_Z, TOF_TILT = 28, 10          # v1.7：22 → 28（打印件离地 32.2）。原来的高度壳往里收得太厉害，小板怎么退都顶内壁，见 BOSS_BACK
COVER_W, COVER_H, COVER_T = 10.0, 6.0, 1.0
TOF_W, TOF_H = 8.0, 4.0
BOSS_T = 2.0                     # 凸台厚度：VL53L1X 芯片高 1.56，模块板贴在凸台背面，芯片顶面离盖片约 0.44
BOSS_BACK = 3.0                  # v1.7：凸台背面再往里加厚 3。凸台背面是仰 10° 的平面、壳下半截往里收，原来 18 × 13 的小板下面约 3.5 会顶进内壁（v1.6.1 起就有）；
                                 # 现在小板贴在局部 y = -5，8 × 4 开孔变成 5 深的小隧道（光束张角 ±13.5° / ±18.5°，芯片顶面离盖片 3.44，光束到盖片处半宽 2.6、半高 1.7，不挡光），
                                 # 固件里要做一次串扰校准


def tof_window():
    """返回 (凸台, 开口)。局部坐标：x 向右，y 沿光轴向前，z 沿窗口向上；y=0 是原来平盖片内表面的位置（只用来定位）。"""
    a = math.radians(TOF_TILT)
    zc = TOF_Z * K
    # 让盖片外表面的下沿刚好落在外壳表面上
    yc = 0.0
    for _ in range(30):
        zb = zc + COVER_T * math.sin(a) - (COVER_H / 2) * math.cos(a)
        yc = prof(zb) - COVER_T * math.cos(a) - (COVER_H / 2) * math.sin(a)
    place = lambda m: m.rotate([TOF_TILT, 0, 0]).translate([0, yc, zc])
    boss = place(box(-9, 9, -BOSS_T - BOSS_BACK, 15, -6.5, 6.5))
    hole = place(box(-TOF_W / 2, TOF_W / 2, -BOSS_T - BOSS_BACK - 1, 1, -TOF_H / 2, TOF_H / 2))
    # v1.8：外面不再放平盖片，改成齐平的曲面长条（tof_strip）。壳上只按光束开通孔：从芯片两个小孔（左右 ±1.6）出发，
    # 左右张 15.5°、上下张 20.5°（比光束 13.5° / 18.5° 各多 2°），一直开到长条背面
    yt = -BOSS_T - BOSS_BACK + 1.56
    L = 20.0
    th, tv = math.tan(math.radians(15.5)), math.tan(math.radians(20.5))
    beam = Manifold.batch_hull([box(-2.0, 2.0, yt, yt + 0.01, -0.4, 0.4),
                                box(-2.0 - L * th, 2.0 + L * th, yt + L, yt + L + 0.01, -0.4 - L * tv, 0.4 + L * tv)])
    return boss, hole + place(beam)


TOF_DIV_T = 1.0                   # 隔墙厚（v1.9.4：0.6 → 1.0，商家要求 1 mm 以上；离发射 / 接收孔 1.2 还有 0.7，光锥照样让开）


def tof_board_relief():
    """凸台背面下方的让位（v1.9.1）：VL53L1X 小板（18 × 13，板厚 1.6 + 背面元件 2）贴在凸台背面，芯片在板子正中时，
    板子下沿的两个角会顶进前壳内壁约 0.3 mm。这里按“芯片在板子正中、再往下偏 1 mm 也放得下”留一块 18.6 × 14.6 的空间（四周 0.3），
    只挖凸台背面往后 1.9（板厚 1.6 + 0.3）那一层里的壳壁（只有板子下沿两个角那里碰得到壁，挖掉不到 0.5），凸台本身不动。"""
    a = math.radians(TOF_TILT)
    zc = TOF_Z * K
    yc = 0.0
    for _ in range(30):
        zb = zc + COVER_T * math.sin(a) - (COVER_H / 2) * math.cos(a)
        yc = prof(zb) - COVER_T * math.cos(a) - (COVER_H / 2) * math.sin(a)
    yb = -BOSS_T - BOSS_BACK
    return box(-9.3, 9.3, yb - 1.9, yb - 0.01, -7.8, 7.3).rotate([TOF_TILT, 0, 0]).translate([0, yc, zc])


def tof_divider():
    """光束孔正中一道竖着的隔墙（v1.8）：把芯片左右的发射孔、接收孔隔开，从芯片前 0.3 到长条背面前 0.3（中间光束经过的地方斜着让开），
    免得发射的光在孔里、或者被透明长条横着导到接收那边。隔墙前沿和长条之间贴一条 0.5 mm 黑泡棉压紧。"""
    a = math.radians(TOF_TILT)
    zc = TOF_Z * K
    yc = 0.0
    for _ in range(30):
        zb = zc + COVER_T * math.sin(a) - (COVER_H / 2) * math.cos(a)
        yc = prof(zb) - COVER_T * math.cos(a) - (COVER_H / 2) * math.sin(a)
    yt = -BOSS_T - BOSS_BACK + 1.56
    # 隔墙伸到长条背面，但把两边光锥扫到的地方挖掉：芯片上发射孔、接收孔离中线按 1.2–2.0 算，光锥左右 14.5°、上下 19.5°
    # （比光束各多 1°）。光锥在离芯片约 3.5 mm 以后会越过中线，所以隔墙中间那段前面是斜着让开的，上下两头一直顶到长条；一条光线都不挡
    wall = box(-TOF_DIV_T / 2, TOF_DIV_T / 2, yt + 0.3, 30, -6.5, 6.5)
    L = 20.0
    th, tv = math.tan(math.radians(14.5)), math.tan(math.radians(19.5))
    for sx in (1, -1):
        x0, x1 = sorted((sx * 1.2, sx * 2.0))
        cone = Manifold.batch_hull([box(x0, x1, yt, yt + 0.01, -0.4, 0.4),
                                    box(x0 - L * th, x1 + L * th, yt + L, yt + L + 0.01, -0.4 - L * tv, 0.4 + L * tv)])
        wall = wall - cone
    wall = wall.rotate([TOF_TILT, 0, 0]).translate([0, yc, zc])
    z0, z1 = TOF_STRIP_ZC - TOF_STRIP_H / 2 - 3, TOF_STRIP_ZC + TOF_STRIP_H / 2 + 3
    return (wall ^ shell_envelope()) - _skin(TOF_STRIP_T + 0.3, 1.0, z0, z1)


# ToF 曲面长条（v1.8）：前壳正前方、腰部光带下面，一条两头圆的长条，外表面和壳面齐平、顺着壳面弯，看不到凹进去的盖片。
# 用透明树脂打，外面抛光，只在内面喷红外透过黑油墨（看着是亮黑色，940 nm 能透过），ToF 隔着它测距。
# 前壳在这里挖一个和长条一样形状的浅坑（径向深 TOF_STRIP_T），长条嵌进去粘牢；坑后面壳里补一块垫板，壁厚不变薄。
# 光束在壳面上的范围约 8.8 宽、离地 30.2–36.8（中心 33.5），长条四周比它大 1 mm 左右。
TOF_STRIP_W, TOF_STRIP_H, TOF_STRIP_ZC = 44.0, 8.4, 33.5   # 长度按网页 3D 里那条（约 45）
TOF_STRIP_T = 1.5                 # 长条径向厚


def _stadium_y(w, h, zc):
    """沿 y 方向拉伸的两头圆的长条（正面看是跑道形），只取前面 y>0。"""
    r = h / 2
    return box(-w / 2 + r, w / 2 - r, 0, 200, zc - r, zc + r) + cyl_y(r, 0, 200, -w / 2 + r, zc, 48) + cyl_y(r, 0, 200, w / 2 - r, zc, 48)


def _skin(r_in_off, r_out_off, z0, z1, n=40):
    """壳面附近的一层：半径从 prof(h)-r_in_off 到 prof(h)+r_out_off。"""
    hs = np.linspace(z0, z1, n)
    return revolve([(prof(h) - r_in_off, h) for h in hs] + [(prof(h) + r_out_off, h) for h in hs[::-1]])


def tof_strip_recess():
    z0, z1 = TOF_STRIP_ZC - TOF_STRIP_H / 2 - 1, TOF_STRIP_ZC + TOF_STRIP_H / 2 + 1
    return _skin(TOF_STRIP_T, 1.0, z0, z1) ^ _stadium_y(TOF_STRIP_W, TOF_STRIP_H, TOF_STRIP_ZC)


def tof_strip_pad():
    """坑后面的垫板：内壁往里加厚 1.5，比坑四周大 2。中间 ToF 凸台那一段不补（凸台本身够厚，背面要贴传感器小板）。"""
    z0, z1 = TOF_STRIP_ZC - TOF_STRIP_H / 2 - 3, TOF_STRIP_ZC + TOF_STRIP_H / 2 + 3
    hs = np.linspace(z0, z1, 40)
    ring = revolve([(inner_r(h) - 1.5, h) for h in hs] + [(inner_r(h) + 0.3, h) for h in hs[::-1]])
    return (ring ^ _stadium_y(TOF_STRIP_W + 4, TOF_STRIP_H + 4, TOF_STRIP_ZC)) - box(-9.5, 9.5, 0, 200, 0, TOF_STRIP_ZC + 8)


def tof_strip():
    """长条本体（机身坐标）：四周比坑小 0.2（v1.9.1 从 0.15 放大，商家打印误差 ±0.1–0.2 也放得进），外表面和壳面齐平，背面离坑底 0.05 留胶。"""
    z0, z1 = TOF_STRIP_ZC - TOF_STRIP_H / 2 - 1, TOF_STRIP_ZC + TOF_STRIP_H / 2 + 1
    return _skin(TOF_STRIP_T - 0.05, 0.0, z0, z1) ^ _stadium_y(TOF_STRIP_W - 0.4, TOF_STRIP_H - 0.4, TOF_STRIP_ZC)


# 腰部光带（v1.6，方案 A）：前后壳在离地 BELT_Z0–BELT_Z1 开一道 3 mm 高的槽，卡进一根 T 形乳白导光条（light_strip，打 2 个）：
# 外面那条卡在槽里、和壳面齐平；里面一圈翻边（上下各比槽宽 BELT_LIP、厚 BELT_FLANGE），后面贴一段 5 mm 宽的 WS2812B 灯带（144 颗/米）。
# 结构：槽穿透壳壁，所以壳里面沿槽做一条封闭的槽道（上筋 + 下筋 + 后墙，壁厚 BELT_RIB），把槽上下两半壳整圈连起来——
#   槽下面那一圈（底盘螺丝柱都在上面）不会只靠几截细颈连着。后墙正中开一个小口走线。
# v1.9：槽和槽道改成整圈（经过两侧轮子上面），前后两段各 180°，一直开到前后壳的合缝。
#   v1.8 以前写的是“开到轮舱口边上、从轮舱口推进去”，其实轮舱口在外壳上只开到离地 23–28，光带那里两头都是实心壳壁，硬导光条推不进去。
#   现在装法：前后壳还没合起来的时候，导光条（贴好灯带）从合缝那头对准槽道，绕机身竖轴转进去（转 180°，另一半壳不在，没有东西挡）。
# 高度：后壳两侧回充红外接收头（离地 34.5，本体到约 38）在下面，槽道下沿离它 1.2。
BELT_Z0, BELT_Z1 = 41.7, 44.7
BELT_LIP, BELT_FLANGE = 1.0, 1.5
BELT_LED_T = 2.6                  # 灯带厚（软板 + 灯珠）
BELT_RIB = 1.6                    # 槽道的筋和后墙厚
BELT_SEAM = 0.2                   # 导光条两头离合缝（y = 0）各让 0.2


def belt_slot():
    """外壳上要挖掉的槽（穿透壳壁）。"""
    return band(BELT_Z0, BELT_Z1, WALL + 3, 0.5, n=12)


def _belt_channel_z():
    za, zb = BELT_Z0 - BELT_LIP - 0.3, BELT_Z1 + BELT_LIP + 0.3       # 槽道里面的上下边（翻边 + 灯带四周留 0.3）
    return za, zb, BELT_FLANGE + BELT_LED_T + 0.5                    # 槽道深（从壳内壁往里量）


def belt_ribs():
    """壳内壁上的封闭槽道：上筋、下筋、后墙连成一体，把槽上下两半壳整圈连起来；后墙正中开一个 6 × 3 的走线口。"""
    za, zb, depth = _belt_channel_z()
    ch = band(za - BELT_RIB, zb + BELT_RIB, 0.5, depth + BELT_RIB, n=10) - band(za, zb, 0.0, depth, n=10)   # 槽道里面从壳内壁算起，不往壳壁里挖
    zm = (za + zb) / 2
    rb = inner_r(zm) - depth                                         # 后墙内表面离中心
    for sy in (1, -1):                                               # 前后两段正中的走线口：只切后墙，不碰壳壁和槽口
        y0, y1 = sorted((sy * (rb - BELT_RIB - 1.0), sy * (rb + 0.5)))
        ch = ch - box(-3, 3, y0, y1, zm - 1.2, zm + 1.2)
    return (ch + belt_gussets()) - belt_slot()   # 槽道不能把槽口又补上


def belt_gussets():
    """槽道后墙外侧的三角加强筋（v1.6.1）：每隔约 30 mm（弧长）一片，厚 1.6，上下各一片，
    一个角贴着槽道后墙，另外两个角连到槽上方 / 下方 8 mm 的壳内壁上，把后墙和上下两半壳撑成一体，摔的时候腰不容易折。
    筋都在后墙外面（朝机身中间那侧），不挡灯带，也不挡导光条转进去。两侧（轮子上面、合缝两边）不放筋：那里有合缝螺丝耳和骨架立板。"""
    za, zb, depth = _belt_channel_z()
    zlo, zhi = za - BELT_RIB, zb + BELT_RIB
    zm = (za + zb) / 2
    rback = inner_r(zm) - depth - BELT_RIB
    def one(ang):
        g = None
        for pts in ([(rback + 0.3, zhi - 0.5), (inner_r(zhi + 8) + 0.6, zhi + 8), (inner_r(zhi) + 0.6, zhi)],
                    [(rback + 0.3, zlo + 0.5), (inner_r(zlo - 8) + 0.6, zlo - 8), (inner_r(zlo) + 0.6, zlo)]):
            p = Manifold.extrude(CrossSection([ccw(pts)]), 1.6).translate([0, 0, -0.8]).rotate([90, 0, 0])
            g = p if g is None else g + p
        return g.rotate([0, 0, ang])
    y = WHEEL_D / 2 + 3
    r0 = inner_r(zm)
    th0 = math.degrees(math.asin(y / r0))
    span = 180 - 2 * th0
    n = int(r0 * math.radians(span) / 30)
    out = None
    for base in (90, 270):
        for k in range(n + 1):
            g = one(base - span / 2 + 5 + (span - 10) * k / max(n, 1))
            out = g if out is None else out + g
    return out ^ solid_inside_all()



def belt_strip(front=True):
    """导光条（前段或后段，机身坐标，两段一样）：外面那条上下比槽各小 0.2（v1.9.1 从 0.15 放大），外表面和壳面齐平；里面翻边。半圈 180°，两头离合缝各 BELT_SEAM。"""
    hs = np.linspace(BELT_Z0 + 0.2, BELT_Z1 - 0.2, 12)
    outer = revolve([(inner_r(h) - 0.05, h) for h in hs] + [(prof(h), h) for h in hs[::-1]])
    flange = band(BELT_Z0 - BELT_LIP, BELT_Z1 + BELT_LIP, -0.05, 0.05 + BELT_FLANGE, n=12)
    return (outer + flange) ^ (box(-200, 200, BELT_SEAM, 200, -10, 200) if front else box(-200, 200, -200, -BELT_SEAM, -10, 200))


def half(front):
    body = shell_body() - cutters()
    if front:
        boss, cut = tof_window()
        solid = shell_envelope()
        body = (body + (boss ^ solid) + tof_strip_pad()) - tof_strip_recess() - cut + tof_divider() - tof_board_relief()
        cs, cc = cam_socket()
        body = (body + (cs ^ solid)) - cc - cam_opening()
    big = 200 * K
    body = body ^ (box(-big, big, 0, big, -big, big) if front else box(-big, big, -big, 0, -big, big))
    if not front:
        body = body + door_rails() + (speaker_posts() ^ solid_inside_all())
    # 腰部光带：开槽 + 内侧两条小筋
    body = (body - belt_slot()) + (belt_ribs() ^ (box(-big, big, 0, big, -big, big) if front else box(-big, big, -big, 0, -big, big)))
    for th in BASE_SCREWS:
        if (math.sin(math.radians(th)) > 0) == front:
            body = body + base_boss(th)
    body = body + top_ledges(front) + cap_mag_pads(front)
    tabs, holes = seam_tabs(front)
    solid_inside = revolve([(0.01, Y0 * K), (prof(Y0 * K), Y0 * K)] + [(prof(h), h) for h in np.linspace(Y0 * K, YCAP * K, 60)] + [(0.01, YCAP * K)])
    for t in tabs:
        body = body + (t ^ solid_inside)       # 耳朵不能戳出外壳
    for h in holes:
        body = body - h
    return body


SPK_Z = 84                        # 出音孔中心离地（未缩放）


def solid_inside_all():
    return revolve([(0.01, Y0 * K)] + [(prof(h) - 0.5, h) for h in np.linspace(Y0 * K, YCAP * K, 90)] + [(0.01, YCAP * K)])


def speaker_y():
    """喇叭（Ø36 或 Ø40）纸盆面所在的平面 y（负数，在后壳里）：壳面在这里上下左右都弯，平的喇叭只能放在离出音孔中心约 9 mm 的平面上，
    外圈刚好不碰壳。"""
    zc = SPK_Z * K
    ys = []
    for ph in np.linspace(0, 2 * math.pi, 72, endpoint=False):
        x, z = 21 * math.cos(ph), zc + 21 * math.sin(ph)
        ys.append(math.sqrt(max(inner_r(z) ** 2 - x * x, 0)))
    return -(min(ys) - 0.3)


SPK_POSTS = [(-12, 72), (12, 72), (-12, 96), (12, 96)]   # 喇叭柱位置（未缩放，和出音孔同一套坐标）


def speaker_posts():
    """后壳内壁上的喇叭座：4 根 Ø5 小柱，内端齐在同一个平面上，喇叭用热熔胶或 B-7000 粘上去。
    v1.9.4：原来 4 根 Ø4 柱在半径 19 的圆上、角度 30°/150°…，正好压在出音孔上（商家说“圆柱错位”）。现在放在出音孔阵列
    相邻四个孔的正中间（离中心 19.5，Ø36 和 Ø40 的喇叭框都压得到），离最近的孔边还有约 0.9 mm，不挡孔。"""
    y = speaker_y()
    posts = None
    for gx, gz in SPK_POSTS:
        p = cyl_y(2.5, -90, y, gx * K, gz * K, 32)
        posts = p if posts is None else posts + p
    return posts


def base_boss(th):
    """外壳内壁底部的一根螺丝柱（Ø6.5，高 BOSS_H）加一条连到壳壁的筋，底面正好顶住底盘上表面。柱上是 M2 铜螺母孔（v1.9.4 起）。"""
    z0 = Y0 * K
    zb0, zb1 = z0 + 2.5, z0 + 2.5 + BOSS_H
    t = math.radians(th)
    x, y = BASE_SCREW_R * math.cos(t), BASE_SCREW_R * math.sin(t)
    boss = cyl_z(3.25, zb0, zb1, x, y, 32)                     # Ø6.5，铜螺母孔 Ø3.3 外面柱壁 1.6
    # 筋伸到壁里、但停在外表面里面 0.5（壁厚 2，照样连牢）；上下各多 1，不和柱顶、柱底共面
    inside = revolve([(0.01, zb0 - 1)] + [(prof(h) - 0.5, h) for h in np.linspace(zb0 - 1, zb1 + 1, 24)] + [(0.01, zb1 + 1)])
    rib = (box(BASE_SCREW_R, 80, -2, 2, zb0, zb1).rotate([0, 0, th])) ^ inside
    if math.sin(t) < 0:
        # v1.9：后面两根柱的筋要给滑门走的那一圈让位，滑门（不带拨片）才能从导轨一头转进去。原来直接减掉滑门扫过的空间，
        # 剩下的筋是一个斜着的 Z 字形（商家说“造型奇怪”），连到壳壁的只有底下 1.4 mm 高的一条。
        # v1.9.4 改成规整的两段：① 柱子到滑门那一圈之间是整高的筋（外端是竖直面）；② 滑门那一圈下面，一块 12 mm 宽、
        # 贴着底口内壁的横板把柱子连到壳壁（高度一直到滑门扫过的下沿，下面就是底盘，不再往下）
        z0d = _door_z()[0] - FIT
        r_in = min(inner_r(z0d) - nfit(*_door_z()) - door_t(_door_z()[0]) - FIT, inner_r(zb0) - 0.5) - 0.3
        upper = rib ^ cyl_z(r_in, zb0 - 1, zb1 + 1, seg=SEG)
        lower = (box(BASE_SCREW_R, 80, -6, 6, zb0, z0d - 0.05).rotate([0, 0, th])) ^ inside     # v1.9.4.1：8 → 12 宽，连到壳壁的截面大一半
        rib = (upper + lower) - door_path()
    return (boss + rib) - insert_hole('z', (x, y, zb0), 1, BOSS_H + 1)     # 铜螺母从底下（底盘那面）压进去


LENS_LIP, LENS_LIP_T = 3.0, 1.2    # 镜片背面翻边：比窗口四周大 3 mm，厚 1.2
LENS_RISE = 0.5                    # 镜片外表面比壳面高 0.5，外沿倒 R0.5 圆边（3D 模型里高 0.7）：
                                   # 摸过去是一道圆滑的小台阶，不会摸到沟；打印 ±0.1–0.2 的高低差也藏在台阶里


def lens():
    """表情窗的弧面镜片（透明树脂打印，内外抛光，内面喷透明茶色漆）。
    · 嵌进窗口的部分：四周比窗口小 FIT，外表面比壳面高 LENS_RISE、外沿是 R LENS_RISE 的圆边，
      往里伸到内壁再往里 0.3，和翻边连成一体；
    · 背面一圈翻边：比窗口四周大 LENS_LIP、厚 LENS_LIP_T，贴在前壳内壁上，用胶粘住。
      翻边顶住内壁，镜片就推不出去，外表面的高度由翻边定住，不靠手感去对。"""
    z0, z1 = WIN_Z0F * K, WIN_Z1F * K                             # 上下由 win_prism 再缩 FIT
    hs = np.linspace(Y0 * K, YCAP * K, 90)                       # 和 shell_body 外壁同一组点
    ro = np.array([prof(h) for h in hs])
    hz = [z0 - 1] + [h for h in hs if z0 - 1 < h < z1 + 1] + [z1 + 1]
    hi = np.linspace(z0 - 1, z1 + 1, 120)
    inner = [(inner_r(h) - 0.3, h) for h in hi[::-1]]
    rmin = min(inner_r(h) for h in hi)
    # 和窗口同一个圆角矩形，四周缩 FIT（角度方向按最小半径换算，外圈间隙更宽）。
    # 圆边用 7 层叠出来：第 k 层往里缩 e、高出壳面 t，(e, t) 落在 R LENS_RISE 的四分之一圆上（每层只差 0.01–0.1，打磨后是圆的）
    inset = None
    for th in np.linspace(0, math.pi / 2, 13):                   # v1.9.3：7 层改 13 层，每层台阶不到 0.07
        e, t = LENS_RISE * (1 - math.cos(th)), LENS_RISE * math.sin(th)
        outer = [(float(np.interp(h, hs, ro)) + t, h) for h in hz]
        layer = revolve(outer + inner, FINE_SEG) ^ win_prism(-FIT - e, rmin)
        inset = layer if inset is None else inset + layer
    zf0, zf1 = WIN_Z0F * K - LENS_LIP, WIN_Z1F * K + LENS_LIP
    rf = min(inner_r(h) for h in np.linspace(zf0, zf1, 60))
    flange = band(zf0, zf1, -0.05, 0.05 + LENS_LIP_T, n=120, seg=FINE_SEG) ^ win_prism(LENS_LIP, rf)
    return inset + flange


# ---------------- 表情屏支架 + 遮光罩 ----------------
# 表情屏是一块平的 2.4 寸 SPI 屏（ST7789），横着装在镜片后面；镜片只是一扇深色的窗，不显示东西。
# 屏幕画面的背景全黑，和茶色镜片融成一片，看不出屏幕的方框，只有发光的眼睛透出来。
# 外壳横竖两个方向都弯，越往上越收：平屏的四角会先碰到壳壁，所以屏幕上沿往后仰 SCR_TILT，
# 屏幕中心在镜片背面后面约 18 mm（脚本运行时打印实际值）。中间这段用一个黑色漏斗形遮光罩包住：
# 前口是整个表情窗（屏幕两边的窗也是黑的，看不到里面的线和骨架），后口是屏幕的显示区。
# 屏幕模块尺寸（买来的零件，不缩放；按自己买到的屏量一下，改这里再重新生成）：
SCR_GLASS = (60.3, 42.7, 2.6)     # 玻璃 + 背光：宽、高、厚
SCR_AA = (48.96, 36.72)           # 显示区（240 × 320 横放）
SCR_PCB_X = (-31.2, 46.0)         # PCB 左右范围（以玻璃中心为 0）：排针那头多出约 15，默认排针在右边（从正面看）
SCR_PCB_T, SCR_BACK = 1.6, 3.0    # PCB 厚、PCB 背面元件高
SCR_TILT = 13.0                   # 屏幕上沿往后仰的角度（度）
SCR_DZ = -9.5                     # 屏幕中心比表情窗中心低多少（往下挪一点，上面两个角才放得进去）。v1.9.4：-5 → -9.5，屏幕框背面顶上和摄像头板子之间那根横杆从 0.3–0.6 变成 2.2
SHROUD_W = 1.6                    # 屏幕框四周的壁厚
SHROUD_RIM = 3.0                  # 遮光罩前口贴壳内壁的那圈宽度（在镜片翻边外面）
SHROUD_SKIN = 2.0                 # v1.9.4：摄像头让位四周补料的厚度（原来 1.2）
SHROUD_LAND = 1.0                 # v1.9.4：漏斗口比表情窗四周小这么多，窗口边上不留刀口


# 摄像头模组（OV5647 树莓派 Zero 款，买来的零件，不缩放）：板子 25 × 24，方形镜头座 8 × 8、高 6–10（120° 广角常见 8–10，两种都让开），
# 板厚 1 + 背面元件和排线座 2.5。镜头座插进前壳里的摄像头座 cam_socket()，顶面顶在挡边上（离盖片背面 CAM_LEDGE）。
CAM_BOARD, CAM_LENS_H, CAM_BACK = (25.0, 24.0), (6.0, 10.0), 3.5


def cam_keepout(margin=1.0):
    """遮光罩要让开的空间（cam_frame() 局部坐标：原点在光轴和盖片背面的交点，z 沿光轴朝外）：
    · 前壳里的摄像头座 cam_socket()（已经放好位置）再放大 0.5；
    · 摄像头模组：方形镜头座占 z −CAM_LEDGE 到 −CAM_LEDGE−高，板子正面贴在镜头座底下，背面元件 CAM_BACK；四周再放 margin。"""
    place = cam_frame()
    # 摄像头座直接取 cam_socket() 的实体（不手抄尺寸），往 ±x、±y、±z 各挪 0.5 取并集，相当于四周放大 0.5
    s0 = cam_socket()[0]
    socket = s0
    # v1.9.1：只沿 ±x、±y、±z 挪的话，方块的棱角那里没放大（遮光罩会贴着摄像头座的棱），所以 26 个方向都挪
    for d in [[0.5 * a, 0.5 * b, 0.5 * c] for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1) if (a, b, c) != (0, 0, 0)]:
        socket = socket + s0.translate(d)
    # v1.9.4：平移叠出来的外形在棱角处有 0.15 深的小台阶，遮光罩贴着它会长出一片 0.15 厚的小毛刺。取凸包，把台阶填平
    socket = Manifold.batch_hull([socket])
    bw, bh = CAM_BOARD
    zf, zr = -CAM_LEDGE - CAM_LENS_H[0], -CAM_LEDGE - CAM_LENS_H[1]   # 板子正面：镜头座最矮 / 最高时
    board = box(-bw / 2 - margin, bw / 2 + margin, -bh / 2 - margin, bh / 2 + margin, zr - 1.6 - CAM_BACK - margin, zf + margin)   # 板厚 1.6 + 背面元件；板子正面也留 margin
    holder = box(-CAM_HOLDER / 2 - margin, CAM_HOLDER / 2 + margin, -CAM_HOLDER / 2 - margin, CAM_HOLDER / 2 + margin, zf, -CAM_LEDGE)
    return socket + place(board + holder)


def _scr_place(m, ys):
    """屏幕局部坐标（x 右，y 沿屏幕法线向前，z 上；玻璃正面中心是原点）→ 机身坐标。"""
    zc = (WIN_Z0F + WIN_Z1F) / 2 * K + SCR_DZ
    return m.rotate([SCR_TILT, 0, 0]).translate([0, ys, zc])


def screen_ys(margin=0.8):
    """屏幕能往前放到哪：玻璃、PCB、背面元件的每个角都离镜片翻边背面 / 壳内壁至少 margin。"""
    zc = (WIN_Z0F + WIN_Z1F) / 2 * K + SCR_DZ
    a = math.radians(SCR_TILT)
    gw, gh, gt = SCR_GLASS
    pts = [(x, 0.0, z) for x in (-gw / 2, gw / 2) for z in (-gh / 2, gh / 2)]
    for d in (-gt, -gt - SCR_PCB_T, -gt - SCR_PCB_T - SCR_BACK):
        pts += [(x, d, z) for x in SCR_PCB_X for z in (-gh / 2, gh / 2)]
    lim = lambda h: inner_r(h) - LENS_LIP_T - 0.35 - margin

    def ok(ys):
        for x, d, z in pts:
            y, h = ys + d * math.cos(a) - z * math.sin(a), zc + z * math.cos(a) + d * math.sin(a)
            if math.hypot(x, y) >= lim(h):
                return False
        return True
    lo, hi = 20.0, 80.0
    for _ in range(50):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if ok(m) else (lo, m)
    return lo


def screen_shroud():
    """表情屏支架 + 遮光罩（一个黑色打印件）：
    · 后面是屏幕框：玻璃从后面放进框里，前面一圈 1 mm 的唇挡住玻璃，唇上的开口正好是显示区 + 每边 0.5；
      PCB 压在框的背面，用两条胶带或几点热熔胶固定；
    · 中间是漏斗：从显示区一直张到整个表情窗，内壁全黑；
    · 前口一圈贴在前壳内壁上（在镜片翻边外面），里圈压住镜片翻边，留 0.35 的胶缝。
      用 B-7000 把前口粘在壳内壁和翻边上：遮光罩一圈都封住，屏幕边上不漏光，同时把镜片从里面压住。"""
    ys = screen_ys()
    gw, gh, gt = SCR_GLASS
    aw, ah = SCR_AA
    lip = 1.0
    # 外形：前口那圈（贴壳内壁的一条带子）和屏幕框外形取凸包，再裁到壳内壁以内
    z0, z1 = WIN_Z0F * K - LENS_LIP - SHROUD_RIM - 1, WIN_Z1F * K + LENS_LIP + SHROUD_RIM + 1
    rf = min(inner_r(h) for h in np.linspace(z0, z1, 60))
    rim = band(z0, z1, -0.1, 3.0, n=120, seg=FINE_SEG) ^ win_prism(LENS_LIP + SHROUD_RIM, rf)
    frame_out = _scr_place(box(-gw / 2 - SHROUD_W, gw / 2 + SHROUD_W, -gt - 0.3, lip, -gh / 2 - SHROUD_W, gh / 2 + SHROUD_W), ys)
    # 裁剪面比前口那圈的外表面（内壁 - 0.1）再往里 0.02：两张面不能重合，否则切出来有几条边被四个面共用（切片软件报不封闭）
    inside = revolve([(0.01, z0 - 5)] + [(inner_r(h) - 0.12, h) for h in np.linspace(z0 - 5, z1 + 5, 120)] + [(0.01, z1 + 5)], FINE_SEG)
    body = Manifold.batch_hull([rim, frame_out]) ^ inside
    hull0 = body
    # 让开镜片翻边（+0.35 胶缝）
    keep = band(z0, z1, 1.0, LENS_LIP_T + 0.05 + 0.35, n=120, seg=FINE_SEG) ^ win_prism(LENS_LIP + 0.35, rf)
    body = body - keep
    # 漏斗内腔：前面是整个表情窗，后面是唇上的显示区开口
    # v1.9.4：原来漏斗口正好等于窗口、深度和放镜片翻边的槽底一样，漏斗壁一开始就斜着往里收，和槽底交成一道刀口（0.5 mm 以下）。
    # 现在漏斗口比窗口四周小 SHROUD_LAND，并且先沿半径直着往里走到前口那圈的里面（3.3），再斜着收到显示区：
    # 窗口边上是一圈 1.3 mm 厚的直壁，不再有刀口。多出来的这一圈在镜片边缘后面，从外面看本来就是黑的
    front = band(z0, z1, 1.0, 3.3, n=120, seg=FINE_SEG) ^ win_prism(-SHROUD_LAND, rf)
    back = _scr_place(box(-aw / 2 - 0.5, aw / 2 + 0.5, lip - 0.01, lip + 0.01, -ah / 2 - 0.5, ah / 2 + 0.5), ys)
    body = body - Manifold.batch_hull([front, back])
    body = body - _scr_place(box(-aw / 2 - 0.5, aw / 2 + 0.5, -1, lip + 0.5, -ah / 2 - 0.5, ah / 2 + 0.5), ys)   # 唇上的开口
    body = body - _scr_place(box(-gw / 2 - 0.3, gw / 2 + 0.3, -gt - 5, 0, -gh / 2 - 0.3, gh / 2 + 0.3), ys)   # 放玻璃的框
    # 让开摄像头模组（不能减 cutters()：里面的表情窗切口沿半径一直伸到壳里，会把整个漏斗切掉）
    ko = cam_keepout()
    # 摄像头板子的让位切到漏斗上沿内壁旁边，只剩 0.2–0.8 mm 的一层皮（一碰就破）。在让位外面补一圈 1.2 mm 厚的料，
    # 只补在原来的外形以内、往漏斗里补；补的地方在漏斗最上沿，屏幕那里是黑底，不挡显示区，也不碰镜片翻边和屏幕框
    # v1.9.4：商家说这圈皮（“横杆”）只有 0.6 mm，要 2 mm：补料从 1.2 加到 SHROUD_SKIN，并且不再只补在原来的外形以内，
    # 可以补到外形外面（仍在外壳内壁以内 0.05），否则靠近外壳的那一侧补不上
    sk = ko
    e, q = SHROUD_SKIN, SHROUD_SKIN / math.sqrt(2)
    for d in ([e, 0, 0], [-e, 0, 0], [0, e, 0], [0, -e, 0], [0, 0, e], [0, 0, -e],
              [0, q, q], [0, -q, q], [0, q, -q], [0, -q, -q], [q, 0, q], [-q, 0, q], [q, 0, -q], [-q, 0, -q]):
        sk = sk + ko.translate(d)
    # 补料离外壳内壁至少 0.3（和前口那圈一样不碰壳），也不高过原来的外形顶面
    zt = hull0.bounding_box()[5]
    clip = revolve([(0.01, z0 - 5)] + [(inner_r(h) - 0.3, h) for h in np.linspace(z0 - 5, zt, 120)] + [(0.01, zt)], FINE_SEG)
    patch = (sk ^ clip) - keep                    # 先并进本体、再统一减掉让位：补料和本体融成一体，不会只碰一条边（切片软件报问题边）
    patch = patch - _scr_place(box(-aw / 2 - 0.5, aw / 2 + 0.5, -1, lip + 0.5, -ah / 2 - 0.5, ah / 2 + 0.5), ys)
    patch = patch - _scr_place(box(-gw / 2 - 0.3, gw / 2 + 0.3, -gt - 5, 0, -gh / 2 - 0.3, gh / 2 + 0.3), ys)
    # 最后减的让位比补料用的大 0.02：补料是让位沿 ±x 等方向平移叠出来的，平移后的面和让位自己的面共面，
    # 减完会剩一层零厚度的皮（切片软件报“问题边”）。放大一点点就切干净了
    body = (body + patch) - cam_keepout(margin=1.02)
    # v1.9.4：摄像头正下方，前口那圈在镜片翻边槽上面还剩一小片“帽檐”（被摄像头让位斜着切过，0.46 mm 厚、1.5 mm 长），去掉
    zk = WIN_Z1F * K + LENS_LIP + 0.35
    body = body - (band(zk - 0.01, z1 + 2, 1.0, 4.0, n=20, seg=FINE_SEG) ^ box(-15, 15, 0, 200, zk - 0.01, z1 + 2))
    # v1.9：玻璃背面以后、PCB 的范围里不留料（原来框边往后多出约 1 mm，PCB 比玻璃宽，会顶在上面，屏幕就贴不到唇上）
    body = body - _scr_place(box(SCR_PCB_X[0] - 0.3, SCR_PCB_X[1] + 0.3, -gt - 20, -gt, -gh / 2 - 0.3, gh / 2 + 0.3), ys)
    body = max(body.decompose(), key=lambda p: p.volume())    # 裁切边上会剩下体积为 0 的碎片，只留主体
    return body.simplify(0.01)    # 去掉存成 STL 后会变成零面积的细小三角形（否则切片软件报“问题边”）


# 顶盖固定（v1.9.6）：原来顶盖只靠一圈止口插在外壳顶口里（单边 0.3 的缝），拎起机器人、摸头、耳朵一摆就会松、会掉。
# 现在顶盖止口下面伸出 CAP_MAG_N 个小块，块底面各粘一颗 Ø3 × 2 圆片磁铁；前后壳顶口里面对应位置各有一块小托板，
# 托板顶面也粘一颗磁铁，两颗磁铁隔着 FIT（0.3）吸住，把顶盖往下拉紧。要拆顶盖直接往上拔（每对约 0.2–0.3 kgf）。
# 位置避开两只耳朵和托碗（0° / 180°）、头顶 4 颗斜着照的红外灯（45° / 135° / 225° / 315°），每颗离红外灯 22.5°。
CAP_MAG_ANG = (67.5, 112.5, 247.5, 292.5)   # 角度：从 +X 逆时针（90 = 正前方）
CAP_MAG_R = 28.5                  # 磁铁中心离机身竖轴（离止口外沿还有 1.1）
CMAG_R, CMAG_T = 1.5, 2.0         # Ø3 × 2 磁铁
CAP_MAG_Z = 132.4                 # 顶盖小块底面（磁铁面）离地；托板顶面比它低 FIT。托板底面 129.1，在摄像头板子最高点（128.6，镜头座高 6 时）上面
CAP_MAG_W = 7.0                   # 小块、托板宽（沿圆周）


def _cap_mag_pocket(z_face, sign):
    """磁铁坑：Ø3.3（单边 0.15 留胶），深 2.1，坑口在 z_face，sign=+1 往上挖、-1 往下挖。"""
    out = None
    for ang in CAP_MAG_ANG:
        z0, z1 = sorted((z_face - sign * 1.0, z_face + sign * (CMAG_T + 0.1)))
        c = cyl_z(hole(CMAG_R + 0.15, 32), z0, z1, CAP_MAG_R, 0, 32).rotate([0, 0, ang])
        out = c if out is None else out + c
    return out


def cap_mag_tabs(r_lip):
    """顶盖止口下面的小块：从止口外沿（r_lip）往里到 CAP_MAG_R - 3.5，从止口里往下伸到 CAP_MAG_Z。"""
    out = None
    for ang in CAP_MAG_ANG:
        b = box(CAP_MAG_R - 3.5, r_lip, -CAP_MAG_W / 2, CAP_MAG_W / 2, CAP_MAG_Z, (YCAP - 3) * K + 2.5).rotate([0, 0, ang])   # 顶面在顶盖内表面下面，磁铁坑上面还剩 1.4
        out = b if out is None else out + b
    return out - _cap_mag_pocket(CAP_MAG_Z, 1)


def cap_mag_pads(front):
    """前后壳顶口里面的小托板（厚 3）：从壳内壁伸到 CAP_MAG_R - 3.5，顶面比顶盖小块低 FIT，顶面粘磁铁。"""
    zt = CAP_MAG_Z - FIT
    out = None
    for ang in CAP_MAG_ANG:
        if (math.sin(math.radians(ang)) > 0) != front:
            continue
        b = box(CAP_MAG_R - 3.5, 80, -CAP_MAG_W / 2, CAP_MAG_W / 2, zt - 3.0, zt).rotate([0, 0, ang])
        out = b if out is None else out + b
    return (out ^ solid_inside_all()) - _cap_mag_pocket(zt, -1)


def cap():
    """顶盖：离地 119 以上，带一圈向下的止口；两个球窝让耳朵的根部插进来（v1.5，原来是两条槽）。
    v1.9.6：止口下面加 4 个放磁铁的小块，和前后壳顶口里的小托板吸住，顶盖不会松、不会掉。"""
    hs = np.linspace(YCAP * K, YTOP * K - 0.01, 40)
    outer = [(prof(h), h) for h in hs] + [(0.0, YTOP * K)]
    # 内表面也沿法向往里 WALL（和外壳一样），盖子边缘不会变成薄片
    top_in = YTOP * K - WALL
    his = [h for h in np.linspace(YCAP * K, top_in, 60) if inner_off(h) > 0.2]
    inner = [(0.0, top_in)] + [(inner_off(h), h) for h in his[::-1]]
    dome = revolve(outer + inner)
    r = min(inner_r(h) for h in np.linspace((YCAP - 3) * K, YCAP * K, 40)) - FIT
    # 止口往上伸进盖子里，直到碰到盖子内壁（多伸 0.5），和盖子连成一体
    join = next(h for h in np.linspace(YCAP * K, top_in, 400) if inner_off(h) <= r - 0.8) + 0.5
    lip = revolve([(r - 1.6, (YCAP - 3) * K), (r, (YCAP - 3) * K), (r, join), (r - 1.6, join)])
    for s_ in (1, -1):                # 止口在托碗那里让开（托碗外面再留 FIT）
        ro = EAR_RB + EAR_GAP + CUP_T + FIT
        lip = lip - ear_place(Manifold.sphere(ro, 96) + cyl_z(ro, 0, 14, seg=96), s_)
    part = dome + lip + cap_mag_tabs(r)
    # 顶盖球窝和托碗共用球心和半径，保留外侧孔沿挡住耳朵球头。
    # 止口在球窝和托碗那里让开
    for s_ in (1, -1):
        part = part - ear_place(Manifold.sphere(EAR_RB + EAR_GAP, 96), s_)
    # 麦克风收音孔：原来声音从耳朵槽进来，v1.5 没有槽了，在顶盖后面开 7 个 Ø1.2 的小孔（中心离中线 MIC_Y），麦克风贴在孔下面
    for dx, dy in [(0, 0)] + [(2.6 * math.cos(math.radians(a_)), 2.6 * math.sin(math.radians(a_))) for a_ in range(0, 360, 60)]:
        part = part - cyl_z(0.6, YCAP * K, (YTOP + 2) * K, dx, MIC_Y + dy, 16)
    return max(part.decompose(), key=lambda b: b.volume())


def _head_inside():
    """机身里面能放东西的空间：顶盖以上按顶盖内表面，往下按外壳内壁。"""
    top_in = YTOP * K - WALL
    hs = np.linspace(60 * K, top_in - 0.05, 200)
    pts = [(0.01, 60 * K)] + [((inner_off(h) if h >= YCAP * K else inner_r(h)) - 0.01, h) for h in hs] + [(0.01, top_in - 0.05)]
    return revolve([(max(r, 0.02), h) for r, h in pts])


def ear_cup():
    """耳朵托碗（打 2 个，左右一样）：一个半球碗托在耳朵根部的球下面（内壁离球 EAR_GAP），碗口往上接一圈裙边，
    一直顶到顶盖内表面，用 B-7000 粘在顶盖里面。碗底开一条缝让拨杆前后摆，缝也挡住拨杆，耳朵不会自己转。
    装法：顶盖翻过来，耳朵从里面往外塞进球窝，再把托碗套上去、压住球、粘好。"""
    ri, ro = EAR_RB + EAR_GAP, EAR_RB + EAR_GAP + CUP_T
    cup = (Manifold.sphere(ro, 96) + cyl_z(ro, 0, 12, seg=96)) - Manifold.sphere(ri, 96) - cyl_z(ri, 0, 13, seg=96)
    cup = cup ^ box(-20, 20, -20, 20, -20, 12)
    # 拨杆的缝：拨杆截面 3 × 5，前后摆 ±EAR_SWING，四周留 0.4
    sweep = None
    for th in np.linspace(-EAR_SWING - 2, EAR_SWING + 2, 9):
        b = box(-1.5 - 0.4, 1.5 + 0.4, -2.5 - 0.4, 2.5 + 0.4, -EAR_LEVER - 6, -EAR_RB + 1.0).rotate([float(th), 0, 0])
        sweep = b if sweep is None else sweep + b
    cup = cup - Manifold.batch_hull([sweep])
    return cup


def ear_cup_placed(s=1):
    """装好位置的托碗：只留机身里面（顶盖内表面以下）那部分，碗口那圈正好贴着顶盖内表面。"""
    return max((ear_place(ear_cup(), s) ^ _head_inside()).decompose(), key=lambda b: b.volume())


# 骨架底边固定（v1.6.1）：底盘下面再拧 2 颗 M2 × 6，拧进骨架底边的两个小凸台（凸台里粘 M2 铜螺母）。这样腰部光带槽下面那一圈外壳
# 不光靠槽道挂在上半身上：下面一圈 → 底盘 → 这 2 颗螺丝 → 骨架 → 合缝螺丝 → 上半身。x = ±21：再往里，螺丝头会碰到充电座里浮起来的接口台。
FRAME_SCREW_X = 21.0


def base_plate():
    """底盘：嵌在外壳底部开口里，带四个滑垫、三个悬崖传感器窗、三个螺丝孔（M2 拧进外壳的螺丝柱）。
    滑垫分在左右两侧（x = ±24.5），中间留出一条空道：倒车上充电座时，滑垫从接口台两边走过去，不会撞上。"""
    z0 = Y0 * K
    inner_r(z0)
    r = R_OPEN - FIT
    p = revolve([(0.01, z0), (r - 0.8, z0), (r, z0 + 0.8), (r, z0 + 2.5), (0.01, z0 + 2.5)])   # 下沿倒角 0.8，过板边更顺
    for x, y in PADS:
        p = p + pad(x, y, z0 + 0.1)                              # 滑垫最低点比轮子最低点高 1 mm，底下是半球圆头
    # 悬崖传感器窗：放得下 TCRT5000 本体（10.2 × 5.8）。前面两个长边前后方向；
    # 后面那个（v1.4）横过来、长边左右方向：它的小板改成往右（+x）伸，不再从立板下面穿到前面（会顶到加长了的电机）
    for (x, y), (hx, hy) in zip(CLIFF, ((2.9, 5.1), (2.9, 5.1), (5.1, 2.9))):
        p = p - box(x * K - hx - FIT, x * K + hx + FIT, y * K - hy - FIT, y * K + hy + FIT, z0 - 1, z0 + 4)
    p = p - cyl_z(hole(12 + FIT, 64), z0 - 1, z0 + 1.0, seg=64)                   # 垫片槽：DIN988 17 × 24 × 1 锰钢垫片，和底面齐平，给座子的磁铁吸
    p = p - cyl_z(hole(8 + FIT, 48), z0 - 1, z0 + 1.6, seg=48)                  # 触点板槽：Ø16 × 1.6 的四环触点板，和底面齐平
    p = p + cyl_z(10.5, z0 + 2.4, z0 + 2.5 + 1.0, seg=64)          # 中间加厚 1 mm：触点板槽（深 1.6）上方从 0.9 变成 1.9 mm
    p = p - cyl_z(2.5, z0 - 1, z0 + 5, seg=24)                    # 触点板背面的 4 根线从这里穿上去
    # 后缘垫块：一块 USB-C 母座转接板（不超过 13 × 10）粘在上面，口朝后对准窗口（往下压 0.1 和底盘连成一体）。
    # v1.3：充电板不再放这里（会和后面那个悬崖传感器挤在一起），改成贴在后面那个电池盒顶上，转接板用线接过去；
    # 垫块从 18 宽收到 14 宽，后面那个悬崖传感器的探头就在垫块右边
    # v1.4：垫块（也就是转接板）中心往 +x 偏 USB_DX：滑门打开后还留一小截挡在窗口一边，插头胶壳宽到 13 也插得到底
    p = p + box(-7 + USB_DX, 7 + USB_DX, -(r - 1), -(r - 9), z0 + 2.4, z0 + 5.5)
    # 电源开关的拨杆槽：SS12D00 微型拨动开关（机身 8.7 × 3.7）热熔胶粘在底盘上面，拨杆从这个 5 × 2.6 的槽伸到底下（露出约 1.5 mm）。
    # 位置是用程序在底盘上扫出来的唯一空位：避开中心接口、滑垫、螺丝、悬崖传感器、电机和骨架；在充电座接口台走的那条道外面
    p = p - box(SW_X - 2.5, SW_X + 2.5, SW_Y - 1.3, SW_Y + 1.3, z0 - 1, z0 + 3.5)
    for a in BASE_SCREWS:              # 三个 M2 过孔，螺丝从底下穿上去拧进外壳的螺丝柱
        p = p - cyl_z(hole(1.0 + FIT, 24), z0 - 1, z0 + 4, BASE_SCREW_R * math.cos(math.radians(a)), BASE_SCREW_R * math.sin(math.radians(a)), 24)
    for sx in (1, -1):                 # 骨架底边那 2 颗 M2 的过孔
        p = p - cyl_z(hole(1.0 + FIT, 24), z0 - 1, z0 + 4, sx * FRAME_SCREW_X, 0, 24)
    return p


def frame():
    """内部骨架：一块立板（在左右方向的平面里，正好在前后壳合缝上）加三层搁板。
    · 立板贴在前壳 4 个合缝螺丝耳后面，4 颗 M2 × 8 从立板后面穿过去拧进前壳（v1.9），装好后不会晃；
    · 最下层：立板前后各放一个 18650 单节电池盒（两节串联）；
    · 中间层：前侧放树莓派 Zero 2 W（四个 M2.5 孔都在立板前侧），后侧放舵机板、降压、功放、电量检测等小板；
    · 最上层：两只 3.7 g 小舵机平躺，输出轴朝外，摇臂用一根钢丝连杆推耳朵的拨杆。立板只做到这层搁板为止；
    · 电机卡在立板下方的两个缺口里，用扎带绑；后面那个悬崖传感器横着装，小板往 +x 伸，不从立板下面过。"""
    FB = Y0 * K + 2.5 + 1.0 + 0.5                                # 骨架底边：底盘中间圆台顶再往上 0.5
    MID = 60 * K + 2.5                                           # 中间层搁板顶面（v1.3 抬高 2.5：电池盒高 21 + 上面贴的降压板 / 充电板 6 也放得下）
    svx, axis, sv_shelf, _ = ear_mount()                         # 舵机摇臂外表面离中线、舵机轴高、最上层搁板顶面
    hs = np.linspace(FB, sv_shelf - 0.5, 70)                      # 立板顶面埋进最上层搁板 0.5，不和搁板顶面共面
    def gap(h):                       # 离内壁：沿半径 1 mm，壁很斜的地方再放大，保证垂直于壁面至少 FIT
        sl = abs(inner_r(h + 0.05) - inner_r(h - 0.05)) / 0.1
        return max(1.0, (FIT + 0.05) * math.sqrt(1 + sl * sl))
    outline = [(inner_r(h) - gap(h), h) for h in hs]
    pts = outline + [(-r, h) for r, h in outline[::-1]]
    plate = Manifold.extrude(CrossSection([ccw(pts)]), 3).translate([0, 0, -1.5]).rotate([90, 0, 0])   # XZ 平面的立板，厚 3
    hi = np.linspace(FB, sv_shelf + 1, 70)
    inside = revolve([(0.01, FB)] + [(inner_r(h) - gap(h), h) for h in hi] + [(0.01, sv_shelf + 1)])
    shelves = [
        box(-40 * K, 40 * K, -36, 36, 35 * K - 2, 35 * K),          # 电池搁板：前后各放一个 18650 单节电池盒（约 82 × 22 × 21）。
        # v1.4 轮子宽到 19，轮顶会顶到电池盒两头：两个电池盒往前后挪开，放在 y = ±13.5 到 ±35.5（轮顶在电池盒底面高度只占 ±12.4）
        box(-36, 36, -30, 34, MID - 2, MID),                        # 主板搁板：前侧树莓派 Zero（65 × 30），后侧小模块
        box(-42, 42, -26, 20, sv_shelf - 2, sv_shelf),              # 舵机搁板：前面放两只舵机，后面一条放电量检测和功放小板
    ]
    f = plate
    for sh in shelves:
        f = f + (sh ^ inside)
    for s in (1, -1):
        # 电机缺口（N20：截面 10 × 12，长 MOTOR_L）和两条扎带槽。缺口前后各多留 4：WHEEL_INSET 量出来和估的不一样，电机能前后挪
        mf = WHEEL_X - WHEEL_W / 2 + WHEEL_INSET                     # 减速箱正面
        x0, x1 = sorted((s * (mf - MOTOR_L - 4), s * (mf + 4)))
        f = f - box(x0, x1, -5, 5, AXLE_Z - 6.2, AXLE_Z + 6.2)
        xt = s * (mf - 16)                                           # 扎带绑在电机机身中间
        # 上面一条扎带槽；下面那条做成从骨架底边往上开的缺口（离电机缺口留 1.3），扎带从底下绕过去，不留薄边
        f = f - box(xt - 2, xt + 2, -5, 5, AXLE_Z + 8, AXLE_Z + 10)
        f = f - box(xt - 2, xt + 2, -5, 5, FB - 1, AXLE_Z - 6.2 - 2.0)        # v1.9.4：缺口上面那根横杆从 1.3 加到 2.0（商家要求）
        # 给轮子让位：按轮子的圆柱让（四周 2 mm），不再整块切掉，电池搁板在轮子前后还能伸出去托住电池盒
        xa, xb = sorted((s * (WHEEL_X - WHEEL_W / 2 - 2), s * 200))
        f = f - cyl_x(WHEEL_D / 2 + 2, xa, xb, 0, AXLE_Z, 96)
        # 圆柱斜着切过电池搁板会留下很薄的尖边：搁板在轮子上方那一段按直边切掉（±17.5），电池盒两头悬空一点没关系
        f = f - box(xa, xb, -17.5, 17.5, 35 * K - 3, 35 * K + 1)
        # 树莓派 Zero 的四个安装孔：58 × 23，M2.5；板子整块在立板前侧（y 1.8–31.8）
        for dy in (5.3, 28.3):
            f = f - cyl_z(hole(1.25 + FIT, 24), MID - 4, MID + 1, s * 29, dy, 24)
        # 舵机：机身平躺（宽 SV_W 朝上），每只两条扎带槽（扎带 2.5 宽），槽在机身前后两头外面
        xm = s * (svx - SV_TOP - SV_H / 2)
        for yy in (-SV_SHAFT - 2.6, SV_L - SV_SHAFT + 0.6):
            f = f - box(xm - 2, xm + 2, yy, yy + 2, sv_shelf - 3, sv_shelf + 1)
    # v1.9.4.1：上面那对合缝螺丝耳在离地 115，可立板只做到最上层搁板（约 111），螺丝耳后面是空的，这两颗螺丝拧不住骨架
    # （v1.9 起就有这个漏洞，整机核对时查出来的）。立板两侧顶上各伸出一块 3 mm 厚的小耳朵，贴在这对螺丝耳后面，
    # 上沿比前壳顶口搁板低 0.7；外沿照样离壳内壁 gap(h)
    zz = SEAM_Z[1]
    hu = np.linspace(sv_shelf - 3, zz + 5, 40)
    inside_up = revolve([(0.01, sv_shelf - 3)] + [(inner_r(h) - gap(h), h) for h in hu] + [(0.01, zz + 5)])
    for s in (1, -1):
        r = inner_r(zz)
        xa, xb = sorted((s * (r - 13), s * (r + 2)))
        f = f + (box(xa, xb, -1.5, 1.5, sv_shelf - 2.5, LEDGE_Z0 - 0.7) ^ inside_up)
    # 合缝螺丝：立板贴在前壳螺丝耳后面，M2 × 8 从立板后面穿过（M2 过孔）拧进前壳；搁板在螺丝耳前后让开
    for zz in SEAM_Z:
        for s in (1, -1):
            r = inner_r(zz)
            f = f - cyl_y(hole(1.0 + FIT, 24), -3, 3, s * (r - 5), zz, 24)
            x0, x1 = sorted((s * (r - 9 - FIT), s * (r + 1)))
            for y0, y1 in ((1.5, 7.5 + FIT), (-7.5 - FIT, -1.5)):
                f = f - box(x0, x1, y0, y1, zz - 4 - FIT, zz + 4 + FIT)
    # v1.9：腰部光带槽道改成整圈，立板两侧边在槽道那里让开（槽道 + FIT）
    za, zb, depth = _belt_channel_z()
    f = f - band(za - BELT_RIB - FIT, zb + BELT_RIB + FIT, 1.0, depth + BELT_RIB + FIT, n=10)
    # （v1.4 起后面那个悬崖传感器的小板往右伸，不再从立板下面穿过去，立板上不用开缺口）
    # 走线孔
    f = f - cyl_y(7, -5, 5, 0, 48 * K, 32) - cyl_y(7, -5, 5, 0, 80 * K, 32)
    # 骨架底边两个小凸台（6 × 7）：底面压在底盘上表面（留 0.2），顶面停在电机缺口下面 0.5；中间粘 M2 铜螺母，M2 × 6 从底盘下面拧上来
    # v1.9.4：凸台从 6 宽加到 6.5（铜螺母孔 Ø3.3 两边各留 1.6），孔改成铜螺母孔，从底下压进去
    zt = AXLE_Z - 6.2 - 0.5
    for sx in (1, -1):
        x = sx * FRAME_SCREW_X
        zb = Y0 * K + 2.5 + 0.2
        f = f + box(x - 3.25, x + 3.25, -3.5, 3.5, zb, zt)
        f = f - insert_hole('z', (x, 0, zb), 1, zt - 0.8 - zb)
    return f


def ear():
    """耳朵（v1.5，球窝式）：根部一个 R EAR_RB 的球 + Ø13.8 的胶囊（局部坐标：球心是原点，z 沿壳面法线），
    球下面伸出一根拨杆（截面 3 × 5），末端一个 Ø1.4 的孔穿 1 mm 钢丝连杆。打 2 个，左右一样。
    胶囊根部半径缩小 0.20 mm，在球心上方 8–10 mm 过渡回原轮廓，避免摆动端点擦到顶盖孔沿。"""
    neck = EAR_R - 0.20
    join = math.acos(neck / EAR_RB)
    root = [(EAR_RB * math.cos(a), EAR_RB * math.sin(a))
            for a in np.linspace(-math.pi / 2, join, 85)[1:-1]]
    tip = [(EAR_R * math.cos(a), EAR_H + EAR_R * math.sin(a))
           for a in np.linspace(0, math.pi / 2, 41)[1:-1]]
    profile = [(0.0, -EAR_RB)] + root + [(neck, EAR_RB * math.sin(join)), (neck, 8.0),
               (EAR_R, 10.0), (EAR_R, EAR_H)] + tip + [(0.0, EAR_H + EAR_R)]
    e = revolve(profile, 192)
    lever = box(-1.5, 1.5, -2.5, 2.5, -EAR_LEVER - 2.5, -EAR_RB + 1.0)
    return e + lever - cyl_x(hole(0.7, 20), -3, 3, 0, -EAR_LEVER, 20)


def fix_slivers(V, Fc, eps=1e-8):
    """v1.9.4.1：去掉面积为零的细长三角形（三个点排成一条线）。直接删会留洞，所以把它和最长边对面的那个三角形
    一起重新分成两个：中间那个点 b 落在最长边 a–c 上，对面三角形 (a, c, d) 改成 (a, b, d) + (b, c, d)。形状不变、仍然封闭。"""
    F = [list(f) for f in Fc]
    for _ in range(5):
        area = lambda f: np.linalg.norm(np.cross(V[f[1]] - V[f[0]], V[f[2]] - V[f[0]])) / 2
        bad = [i for i, f in enumerate(F) if f is not None and area(f) < eps]
        if not bad:
            break
        edge = {}
        for i, f in enumerate(F):
            if f is None:
                continue
            for k in range(3):
                edge[(f[k], f[(k + 1) % 3])] = i
        for i in bad:
            f = F[i]
            if f is None or area(f) >= eps:
                continue
            L = [np.linalg.norm(V[f[(k + 1) % 3]] - V[f[k]]) for k in range(3)]
            k = int(np.argmax(L))
            a, c, b = f[k], f[(k + 1) % 3], f[(k + 2) % 3]      # 有向边 a→c 是最长边，b 在它上面
            j = edge.get((c, a))
            if j is None or F[j] is None:
                continue
            g = F[j]
            r = g.index(c)
            d = g[(r + 2) % 3]                                   # g = (c, a, d)
            F[i], F[j] = None, None
            F.append([c, b, d]); F.append([b, a, d])
            edge = {}
            for ii, ff in enumerate(F):
                if ff is None:
                    continue
                for kk in range(3):
                    edge[(ff[kk], ff[(kk + 1) % 3])] = ii
    return np.array([f for f in F if f is not None])


def save(name, m):
    mesh = m.to_mesh()
    V = np.asarray(mesh.vert_properties)[:, :3].astype(np.float64)
    tm = trimesh.Trimesh(vertices=V, faces=fix_slivers(V, np.asarray(mesh.tri_verts)), process=False)
    os.makedirs(OUT, exist_ok=True)
    tm.export(os.path.join(OUT, name + ".stl"))
    lo, hi = tm.bounds
    print(f"{name:12s} 封闭={tm.is_watertight}  体积={tm.volume / 1000:6.1f} cm³  "
          f"尺寸={hi[0] - lo[0]:.1f} × {hi[1] - lo[1]:.1f} × {hi[2] - lo[2]:.1f} mm  三角面={len(tm.faces)}")
    return tm


def iface(t, r_edge, pins, floor=3):
    """在托盘 / 底板上加接口凸台：6 个圆片磁铁坑、弹针孔、凸台下面的走线腔，以及一条通到后边缘的走线槽。
    t 的上表面是 Z=0，底板厚 floor。r_edge：后边缘离中心的距离，走线槽通到这里。"""
    boss_h = Y0 * K - 0.5                                        # 凸台顶离底盘垫片 0.5 mm
    t = t + Manifold.cylinder(boss_h, 16, 15.5, 128)              # 接口凸台：磁铁坑外圈约 1.7 mm（v1.1 是 0.7）
    for a in MAG_ANG:                                            # 6 个 Ø6 × 3 磁铁坑，深 3.1（磁铁顶面比凸台低 0.1）
        t = t - cyl_z(hole(MAG_D / 2 + FIT, 32), boss_h - MAG_T - 0.1, boss_h + 1, MAG_R * math.cos(math.radians(a)), MAG_R * math.sin(math.radians(a)), 32)
    t = t - cyl_z(8.5, -(floor - 1.5), boss_h - 4.6, seg=48)     # 走线腔：弹针尾巴在这里焊线；上面离磁铁坑 1.5，底下留 1.5
    for r, a in pins:                                            # 弹针孔：Ø1.5 的针 + 间隙，胶固定；针头露出凸台约 1.2 mm
        t = t - cyl_z(hole(0.75 + FIT, 16), -(floor - 1.5), boss_h + 1, r * math.cos(math.radians(a)), r * math.sin(math.radians(a)), 16)
    t = t - box(-1.5, 1.5, -(r_edge + 1), -6, -(floor - 1.5), 0.1)  # 走线槽，宽 3 深 1.5（槽底留 1.5），装好后用胶带盖住
    return t


def clip_tray():
    """显示器夹座的上半部分：托盘 + 围边 + 磁铁凸台 + 夹板 + 前唇 + 铰链耳。托盘上表面是 Z=0。"""
    reach = math.hypot(WHEEL_X + WHEEL_W / 2, WHEEL_D / 2)       # 机器人原地转一圈，轮子外角扫过的半径
    ri = reach + 2.5                                             # 托盘内半径
    t = Manifold.cylinder(3, ri + 2.5, ri + 2.5, SEG).translate([0, 0, -3])                 # 托盘底，厚 3
    t = t + (Manifold.cylinder(8, ri + 2.5, ri + 2.5, SEG) - Manifold.cylinder(9, ri, ri, SEG))   # 围边，高 8
    t = iface(t, ri + 2.5, PINS_USB)
    t = t + box(-32, 32, -34, 16, -6, -3)                        # 压在屏幕顶面的夹板，宽 64
    t = t + box(-32, 32, 13, 16, -22, -6)                        # 前唇，向下 16
    for s in (1, -1):                                            # 铰链耳
        x0, x1 = sorted((s * 21, s * 29))
        t = t + box(x0, x1, -42, -30, -15, -3)
    t = t - cyl_x(hole(1.5 + FIT, 24), -40, 40, -36, -10, 24)              # 铰链轴孔，穿 M3 螺丝
    # 托盘后侧的 USB-C 小板仓：放一块带 D+/D− 的 USB-C 母座转接板（约 15 × 10），口朝后，线接电脑
    yb = -(ri + 2.5)
    t = t + box(-10, 10, yb - 13, yb + 1, -3, 8)
    t = t - box(-8.5, 8.5, yb - 11.5, yb, -1.5, 9)               # 上面敞口，放好板子后用胶带或热熔胶封
    t = t - box(-5, 5, yb - 14, yb - 11.4, 0.6, 4.6)             # 母座开口 10 × 4
    t = t - box(-1.5, 1.5, yb - 0.5, -(ri - 1), -2, 2)           # 穿过围边，接上走线槽
    return t


# ---------------- 地面充电座（能自己倒车开上来的版本） ----------------
# 坐标：接口台中心是原点，后墙在 -Y，机器人从 +Y 那边倒车进来。底板上表面 Z=0，地面 Z=GROUND。
# v1.2：底板从 3 加厚到 4.1，放得下更厚的底盖环、凸缘和内唇；直接平放在地上，不再垫 2 mm 脚垫
# （脚垫会把缓坡边缘垫高到 2.6 mm，比机器人滑垫离地的 1 mm 还高，倒车会顶住）。
GROUND = -4.1
DOCK_R = 84 * K                   # 底板半径
RAMP_W, RAMP_LIP = 29.0, 0.6      # 底板外圈 29 mm 宽的缓坡，坡度约 7°；边缘 0.6 mm 不能再厚：要比机器人滑垫离地的 1 mm 低
DOCK_YF = -(RB * K + 8)           # 后墙正面
DOCK_WD = 22.0                    # 后墙厚度（里面放信标板、USB-C 转接板和配重）
DOCK_ACCESS_W = 60.0              # 后侧装料口宽
DOCK_ACCESS_Z0, DOCK_ACCESS_Z1 = 8.0, 92.0
DOCK_ACCESS_R = 3.0               # 装料口圆角
RAIL_X = WHEEL_X + WHEEL_W / 2 + 2    # 导轨内侧：轮子外侧再留 2 mm
RAIL_H, RAIL_T = 5.0, 3.0
PLUG_R, PLUG_FT = 14.8, 1.2       # 浮动接口台：本体半径（磁铁坑外圈 1.5 mm）、底部凸缘厚
PLUG_FL = PLUG_R + FIT + 1.2      # 凸缘半径：比内唇开口多 1.2，卡得住
PLUG_FLOAT = 2.0                  # 接口台能左右（X 方向）各滑 2 mm：轮子在导轨里还有 ±2 mm 余量，靠磁铁把接口台拉到垫片正下方
PLUG_DOWN, PLUG_UP = 3.6, 7.0    # 接口台校核高度；底盘接触高度为 6.9
PLUG_STOP_GAP = 0.30             # 接口台顶面到 7.0 时，凸缘上方到内唇的轴向余量
SLEEVE_TOP = 3.6
CAP_T = 1.6                       # 底盖环厚（v1.1 是 0.8）
CAP_R = PLUG_FL + FIT + PLUG_FLOAT + 2.0     # 盖住套筒底口，四周多 2 mm 粘胶
PLUG_Z0 = GROUND + CAP_T          # 接口台落下时底面的高度（压在底盖环上）
PLUG_H = PLUG_DOWN - PLUG_Z0
LIP_Z = PLUG_Z0 + PLUG_FT + (PLUG_UP - PLUG_DOWN) + PLUG_STOP_GAP
BEACON_Z = IR_RX_Z * K            # 信标灯高度 = 机器人接收头高度
BEACON_SIDE = 27                  # 左右两颗信标灯斜着照的角度（度）
BEACON_OFFSET = 12.0              # 斜孔轴心在后墙正面后 7 mm 处的横向偏移
# 轮子挡块（v1.3）：两条导轨的最里面各一块，机器人倒车时【轮子】顶上去就停。
# v1.2 是外壳后背碰挡块：机身在滑垫上能前后点头 ±4°，后背是弧面，停的位置会前后差 ±3 mm，
# 而地线弹针要落在宽 0.8 的环上（前后只能差 ±0.4），会经常充不上。轮子绕轮轴转，最后面那一点永远在轮轴正后方一个半径，
# 停的位置和机身点不点头无关。
# 挡块比轮轴低（高 10.5）：轮舱后面的外壳离地 12 以上才有，挡块高了会顶到外壳。轮子的胶圈顶在挡块上沿那条棱上，
# 机身中心正好在接口台上方。要爬上 10.5 的台阶每个轮子得推约 3.2 N，N20 堵转只有约 2.6 N，爬不上去。
WSTOP_Z1 = 10.5                   # 挡块顶面（板面以上）
WSTOP_IN = 2.0                    # 挡块里侧边在轮心往里多少（v1.4）
WSTOP_T = 5.0                     # 挡块前后厚（整块都在轮舱开口 ±25 以内，机身点头也碰不到外壳）


def stadium(hx, hy, z0, z1, cut=False):
    """俯视是跑道形（X 方向长）的柱子：半长 hx、半宽 hy。cut=True 时当孔用，圆头按外切算，不会比标称小。"""
    if cut:
        e = hole(hy, 128) - hy
        hx, hy = hx + e, hy + e
    d = max(hx - hy, 0.01)
    return box(-d, d, -hy, hy, z0, z1) + cyl_z(hy, z0, z1, -d, 0, 128) + cyl_z(hy, z0, z1, d, 0, 128)


def rail(x_sign):
    """一侧导轨：靠墙一段笔直，前面一段往外张开 20°，像个漏斗，把轮子引到正中。"""
    xs = x_sign
    pts = [(xs * RAIL_X, DOCK_YF + 1), (xs * RAIL_X, 5.0), (xs * (RAIL_X + 12), 38.0),
           (xs * (RAIL_X + 12 + RAIL_T), 38.0), (xs * (RAIL_X + RAIL_T), 5.0), (xs * (RAIL_X + RAIL_T), DOCK_YF + 1)]
    m = Manifold.extrude(CrossSection([ccw(pts)]), RAIL_H - GROUND + 0.5).translate([0, 0, GROUND - 0.5])
    return m


def beacon_block():
    """后墙里的信标块：三颗 5 mm 红外灯。中间一颗在 8 mm 长的 Ø2.4 细孔后面，光束很窄，只照正前方一条线；
    左右两颗斜着 27° 往两边照（和中间那束有一点重叠，不留空隙）。返回 (实体, 要挖掉的孔)。"""
    y0, y1 = DOCK_YF - 16, DOCK_YF
    z = BEACON_Z
    solid = box(-20, 20, y0, y1, z - 7, z + 7)
    holes = cyl_y(1.2, DOCK_YF - 9, DOCK_YF + 1, 0, z, 24)                 # 中间：细长光阑
    holes = holes + cyl_y(hole(2.5 + FIT, 32), y0 - 1, DOCK_YF - 8.9, 0, z, 32)       # 中间：灯座
    holes = holes + cyl_y(hole(2.9 + FIT, 32), y0 - 1, y0 + 1.0, 0, z, 32)            # 后侧凸缘沉孔
    for s_ in (1, -1):
        h = cyl_y(hole(2.5 + FIT, 32), -13, 14, 0, 0, 32).rotate([0, 0, -s_ * BEACON_SIDE]).translate([s_ * BEACON_OFFSET, DOCK_YF - 7, z])
        holes = holes + h
    return solid, holes


def dock_base():
    """地面充电座：
    · 底板外圈是一圈 7° 的缓坡，边缘只有 0.6 mm 厚，轮子和滑垫都能顺着开上来；
    · 左右两条低导轨（高 5）做成漏斗，把轮子引到正中，最后左右各只留 2 mm 余量；
    · 中间是套筒，里面放浮动接口台（dock_plug，单独打印）：平时落下去，机器人倒车经过时碰不到；
      到位后磁铁把它吸起来、左右拉正，贴住底盘垫片，两根弹针接通 VBUS 和 GND；
    · 两条导轨最里面各有一块轮子挡块，定住前后位置：机器人倒车、两个轮子顶到挡块就停，正好在接口台上方（和机身点不点头无关）；
    · 后墙正面有三颗红外信标灯（左、中、右）和状态灯缝；背面装料口供装板和配重，下面保留独立 USB-C 口。"""
    plate = revolve([(0.01, GROUND), (DOCK_R, GROUND), (DOCK_R, GROUND + RAMP_LIP), (DOCK_R - RAMP_W, 0), (0.01, 0)])
    yf, d = DOCK_YF, DOCK_WD
    w, h = 30 * K, 85 * K
    wall = box(-w, w, yf - d, yf, GROUND - 0.5, h) - box(-w + 2, w - 2, yf - d + 2, yf - 2, -1, h - 2)
    bs, bh = beacon_block()
    wall = wall + (bs ^ box(-w, w, yf - d, yf, GROUND - 0.5, h))
    wall = wall - bh
    wall = wall - box(-5, 5, yf - d - 1, yf - d + 3, 1.5, 5.5)                # 背面 USB-C 开口 10 × 4
    # 只穿透背板，保留上下横梁和两侧边框。装好电路后可用可拆绝缘片遮住后口。
    hw = DOCK_ACCESS_W / 2
    z0, z1, rr = DOCK_ACCESS_Z0, DOCK_ACCESS_Z1, DOCK_ACCESS_R
    y0, y1 = yf - d - 1, yf - d + 3
    opening = box(-hw + rr, hw - rr, y0, y1, z0, z1) + box(-hw, hw, y0, y1, z0 + rr, z1 - rr)
    for x in (-hw + rr, hw - rr):
        for z in (z0 + rr, z1 - rr):
            opening = opening + cyl_y(rr, y0, y1, x, z, 32)
    wall = wall - opening
    wall = wall - box(-15 * K, 15 * K, yf - 3, yf + 1, 70 * K, 70 * K + 3)    # 正面状态灯缝
    # 轮子挡块：在导轨槽里，只比轮子左右各宽 1.5；挡块面的位置让轮子（半径 wr）顶到上沿时机身中心在 y = 0
    wr = WHEEL_D / 2
    yface = -math.sqrt(wr ** 2 - (wr - WSTOP_Z1) ** 2)
    stops = None
    for s_ in (1, -1):
        # v1.4 轮子宽 19：挡块只挡轮胎靠外的一半（轮心往里 WSTOP_IN 起），里侧那段外壳离地低，机身后仰倒车时会擦到
        x0, x1 = sorted((s_ * (WHEEL_X - WSTOP_IN), s_ * (WHEEL_X + WHEEL_W / 2 + 1.5)))
        b = box(x0, x1, yface - WSTOP_T, yface, GROUND - 0.5, WSTOP_Z1)
        # 顶面后半段往后斜下去（到后沿只高 6）：机身后仰时轮舱后面的外壳下沿会比挡块低一点，倒车碰到斜面就顺着滑上去、被托正
        slope = math.atan2(WSTOP_Z1 - 6.0, WSTOP_T - 1.0)
        b = b - box(x0 - 1, x1 + 1, -20, 0, 0, 20).rotate([math.degrees(slope), 0, 0]).translate([0, yface - 1.0, WSTOP_Z1])
        stops = b if stops is None else stops + b
    t = (plate + wall + rail(1) + rail(-1) + stops) ^ box(-300, 300, -300, 300, GROUND, 300)   # 墙、导轨先往下多伸 0.5，再沿地面切平：底面是一个干净的平面
    # 接口台套筒：俯视是跑道形，左右长（接口台能左右滑 2 mm），顶面离底板 3.6（比机器人外壳最低处还低），
    # 上口一圈内唇在前后两边压住接口台的凸缘，吸起来也拔不出去
    fx, fy = PLUG_FL + FIT + PLUG_FLOAT, PLUG_FL + FIT
    t = t + stadium(fx + 1.2, fy + 1.5, -0.5, SLEEVE_TOP)
    t = t - stadium(fx, fy, PLUG_Z0, LIP_Z, cut=True)                                    # 凸缘上下、左右滑的腔
    t = t - stadium(PLUG_R + FIT + PLUG_FLOAT, PLUG_R + FIT, LIP_Z - 1, SLEEVE_TOP + 1, cut=True)   # 本体穿出内唇
    t = t - cyl_z(hole(CAP_R + FIT, 64), GROUND - 1, PLUG_Z0, seg=64)                      # 底面沉槽，放底盖环（和底面齐平）
    # 底面走线槽：从套筒通到后墙里，宽 3 深 1.5；进墙的地方往上打穿
    t = t - box(-1.5, 1.5, yf - 8, -(CAP_R - 2), GROUND - 1, GROUND + 1.5)
    t = t - box(-1.5, 1.5, yf - 8, yf - 3, GROUND - 1, 0.5)
    # 底面 4 个 1 mm 深的浅坑，贴 1 mm 自粘防滑垫后和底面齐平（不垫高充电座）
    for a in (45, 135, 225, 315):
        t = t - cyl_z(8.3, GROUND - 1, GROUND + 1.0, 55 * math.cos(math.radians(a)), 55 * math.sin(math.radians(a)), 48)
    return t


def dock_plug():
    """浮动接口台：工作抬升 3.30 mm，套筒机械行程 3.70 mm，左右各滑 2 mm。顶面一圈 6 颗 Ø6 × 3 圆片磁铁，中间两根弹针（VBUS、GND）。
    平时靠自重落在底盖环上（顶面离底板 3.6）；机器人停到位，磁铁隔着空气把它吸上去，贴住底盘的锰钢垫片。打印时凸缘朝下。"""
    H = PLUG_H
    p = cyl_z(PLUG_FL, 0, PLUG_FT, seg=64) + revolve([(0.01, PLUG_FT - 0.1), (PLUG_R, PLUG_FT - 0.1), (PLUG_R, H - 0.3), (PLUG_R - 0.3, H), (0.01, H)])
    for a in MAG_ANG:                                                                    # 6 个 Ø6 × 3 磁铁坑
        p = p - cyl_z(hole(MAG_D / 2 + FIT, 32), H - MAG_T - 0.1, H + 1, MAG_R * math.cos(math.radians(a)), MAG_R * math.sin(math.radians(a)), 32)
    p = p - cyl_z(8.5, -1, H - 4.6, seg=48)                                              # 弹针尾巴焊线的腔（上面离磁铁坑 1.5）
    for r, a in PINS_POWER:
        p = p - cyl_z(hole(0.75 + FIT, 16), -1, H + 1, r * math.cos(math.radians(a)), r * math.sin(math.radians(a)), 16)
    return p


def dock_cap():
    """底盖环：从充电座底面卡进沉槽，托住接口台，用 502 或热熔胶粘住。中间的孔和一道缺口让弹针的线出来，接到走线槽。"""
    c = cyl_z(CAP_R, 0, CAP_T, seg=64) - cyl_z(9.0, -1, CAP_T + 1, seg=48)
    return c - box(-1.6, 1.6, -CAP_R - 1, -8, -1, CAP_T + 1)   # 缺口对着底面走线槽


def clip_leg():
    """夹座的后撑脚：绕 M3 螺丝转，靠扭簧或橡皮筋压在屏幕背面。铰链轴心在原点，撑脚向下。"""
    leg = cyl_x(4.5, -20.5, 20.5, 0, 0, 32) + box(-20.5, 20.5, -3, 3, -80, 0)
    leg = leg + box(-20.5, 20.5, -3, 9, -80, -64)                # 末端加厚，贴硅胶垫
    leg = leg - cyl_x(hole(1.5 + FIT, 24), -25, 25, 0, 0, 24)
    for x in (-12, 12):                                          # 两个挂橡皮筋的小钩槽
        leg = leg - box(x - 2, x + 2, -4, -1, -30, -24)
    return leg


if __name__ == "__main__":
    print(f"比例 {K:.2f}：整机约 {2 * RB * K:.0f} × {2 * RB * K:.0f} × {YTOP * K:.0f} mm，壁厚 {WALL} mm")
    parts = {"lens": lens(), "screen_shroud": screen_shroud(), "shell_front": half(True), "shell_back": half(False), "top_cap": cap(), "base_plate": base_plate(), "frame": frame(), "ear": ear(), "ear_cup": ear_cup_placed(1), "light_strip": belt_strip(True), "tof_strip": tof_strip(), "clip_tray": clip_tray(), "clip_leg": clip_leg(), "usb_door": usb_door(), "usb_knob": usb_knob(), "dock_base": dock_base(), "dock_plug": dock_plug(), "dock_cap": dock_cap()}
    for n, m in parts.items():
        save(n, m)
