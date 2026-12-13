"""Run K5 MySQL checks against the explicitly named independent configuration, never old .env files."""
from pathlib import Path
import os
import subprocess

root = Path(__file__).resolve().parents[1]
from knowledge_k5_config import settings
values=settings()
environment = {name: os.environ[name] for name in ('PATH', 'HOME', 'JAVA_HOME', 'TMPDIR') if name in os.environ}
environment.update(values, RUN_MYSQL_KNOWLEDGE='true',RUN_MYSQL_KNOWLEDGE_K5='true',KNOWLEDGE_TEST_REDIS_PORT='6349',KNOWLEDGE_TEST_STORAGE_PATH=str(root/'experiments/work/knowledge/k5/java-originals'), MAVEN_USER_HOME=str(root / 'work/cache/maven-home'))
# Select every ordinary unit/contract test plus K1/K2/K3 database suites in the new K5 database.
# Other stages' database fixtures are outside this run, not counted as passing or skipped.
tests=[]
for source in (root/'java-business-api/src/test/java').rglob('*Test.java'):
    text=source.read_text()
    if '@EnabledIfEnvironmentVariable' not in text or source.stem in ('MysqlKnowledgeImportTest','MysqlKnowledgeIndexTest','MysqlKnowledgeSearchTest'):
        tests.append(source.stem)
result = subprocess.run([str(root / 'java-business-api/mvnw'), '-q', '-f', str(root / 'java-business-api/pom.xml'),
    '-Dmaven.repo.local=' + str(root / 'work/cache/m2'),
    '-Dtest='+','.join(tests), 'test'], env=environment, cwd=root)
raise SystemExit(result.returncode)
