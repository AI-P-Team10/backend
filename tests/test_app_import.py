import subprocess
import sys


def test_app_registers_all_models():
    """앱만 import 해도 모든 모델이 등록돼야 한다 (테스트는 conftest 가 모델을 import 해서 가려짐).

    빠지면 files.action_id → actions 같은 FK를 못 찾아 INSERT 시 500 이 난다.
    """
    code = "import app.main; from app.db.base import Base; Base.metadata.sorted_tables"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
