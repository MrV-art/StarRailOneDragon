# ASU config 的极简替身：只提供 utils.py / diver.py 真正用到的属性。
#
# angles：bias(像素) -> mouse_move 步数的查找表，原值取自
# ASU utils/diver/config.py（109 项，原文件降序，其 __init__ 里做了 [::-1]）。

from __future__ import annotations

ANGLES = [-918, -907, -893, -872, -849, -827, -807, -786, -765, -744, -725, -707, -687, -668, -649, -630, -613, -592, -576, -555, -540, -523, -506, -486, -473, -457, -440, -422, -407, -391, -375, -354, -339, -329, -311, -297, -284, -268, -255, -235, -221, -206, -196, -173, -152, -145, -131, -117, -99, -89, -76, -56, -45, -31, -14, 0, 12, 28, 44, 59, 73, 87, 101, 118, 134, 146, 160, 192, 205, 222, 235, 251, 265, 280, 297, 313, 327, 342, 358, 374, 391, 408, 422, 438, 456, 472, 489, 505, 523, 538, 557, 574, 594, 612, 629, 648, 667, 685, 704, 724, 745, 765, 784, 805, 828, 848, 870, 891, 912]


class _Config:
    def __init__(self):
        self.angles = list(ANGLES)
        # 鼠标增益倍率（ASU 默认 1.0；我们 1080 坐标空间下也先用 1.0，慢了再调）
        self.multi = 1.0
        self.enable_portal_prior = 0
        self.portal_prior = {"奖励": 3, "事件": 3, "战斗": 2, "遭遇": 2,
                             "商店": 1, "财富": 1}
        self.long_press_sprint = 0
        self.long_range_list = []
        self.origin_key = ["f", "m", "shift", "v", "e", "w", "a", "s", "d", "1", "2", "3", "4"]
        self.mapping = self.origin_key
        # diver.py 会用到的杂项
        self.diffi = 5
        self.team = ""
        self.skill_char = []
        self.timezone = "Asia/Shanghai"
        self.weekly_mode = 0
        self.save_cnt = 0

    def read(self, *a, **kw):
        # ASU 从 info.yml 读配置；我们固定配置，直接返回 True
        return True


config = _Config()
