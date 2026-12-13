#!/usr/bin/env python
"""WP2 step 7 (A10) · 创建首个运营与首个审核员账号（生产用它替代播种）。

背景：生产环境 ``default_accounts_enabled`` 恒为假（``MINNA_ENV=production``
下启动不再播种四个试点账号），首个员工账号由本脚本显式创建。幂等：手机号
已存在时不改角色与校区归属（若角色不同则以本脚本的目标角色为准），只把密码
身份钉到提交的密码上，可重复执行修正密码。

密码要求与注册一致：至少 8 位，含字母和数字（WP2 第 5 步）。

用法：
    MINNA_BOOTSTRAP_OPS_PHONE=+8613800000000 \\
    MINNA_BOOTSTRAP_OPS_PASSWORD='...' \\
    MINNA_BOOTSTRAP_REVIEWER_PHONE=+8613800000001 \\
    MINNA_BOOTSTRAP_REVIEWER_PASSWORD='...' \\
    python scripts/bootstrap_staff.py

四个环境变量任缺其一时，缺的项交互式输入（密码不回显）。输出只打印编号和
角色，不打印密码；脚本不写日志、不落对话正文。
"""
from __future__ import annotations

import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main() -> int:
    from minna.domains.admin_users import service

    accounts = service.bootstrap_staff_from_env()
    print(f"bootstrap 完成：{len(accounts)} 个员工账号就绪（幂等，可重复执行）")
    for account in accounts:
        print(f"  {account['role']}: {account['id']} ({account['phone_e164']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
