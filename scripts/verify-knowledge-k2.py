"""Run K2 MySQL checks against the explicitly named independent configuration, never old .env files."""
from pathlib import Path
import os
import subprocess

root = Path(__file__).resolve().parents[1]
config = root / '.env.mysql.knowledge'
allowed = {'COMPOSE_PROJECT_NAME', 'MYSQL_HOST_PORT', 'MYSQL_DATABASE', 'MYSQL_USER', 'MYSQL_PASSWORD', 'MYSQL_ROOT_PASSWORD', 'MYSQL_JDBC_URL'}
values = dict(line.split('=', 1) for line in config.read_text().splitlines() if line and not line.startswith('#'))
if set(values) != allowed or values['MYSQL_DATABASE'] != 'after_sales_knowledge_c99' or values['COMPOSE_PROJECT_NAME'] != 'after-sales-knowledge-c99' or values['MYSQL_HOST_PORT'] != '3339':
    raise SystemExit('Refusing a non-isolated database configuration')
environment = {name: os.environ[name] for name in ('PATH', 'HOME', 'JAVA_HOME', 'TMPDIR') if name in os.environ}
environment.update(values, RUN_MYSQL_KNOWLEDGE='true', MAVEN_USER_HOME=str(root / 'work/cache/maven-home'))
result = subprocess.run([str(root / 'java-business-api/mvnw'), '-q', '-f', str(root / 'java-business-api/pom.xml'),
    '-Dmaven.repo.local=' + str(root / 'work/cache/m2'),
    '-Dtest=MysqlKnowledgeImportTest,MysqlKnowledgeIndexTest,KnowledgeContentTest,DatabaseMigrationsTest,PortalAccessFilterTest', 'test'], env=environment, cwd=root)
raise SystemExit(result.returncode)
