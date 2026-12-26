"""前の役（A〜G）の文字で書いた試験のための固定：運用の道具に、7 役だけの時のプロファイル（fixtures/project_former.toml）を読ませる。
道具を読み込む前に import する。体制の正本（profiles/）を替えても、これらの試験は替わらない。新しい役の試験は test_ops_roles.py。"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OLD = os.path.join(HERE, "fixtures", "project_former.toml")
sys.path.insert(0, os.path.join(HERE, "..", "tools", "ops"))
import roles  # noqa: E402

roles.PROFILE = OLD
os.environ["ARH_PROFILE"] = OLD                  # 別の処理で流す道具の分
