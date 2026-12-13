"""S7 Redis command/config regression without reading S7 secrets or starting the demo instance."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch,Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import s7


class S7RedisTests(unittest.TestCase):
    """Check backwards-compatible port settings and one-command service inclusion using local fakes."""
    def test_legacy_two_port_settings_gain_cache_port_without_reading_secrets(self):
        with tempfile.TemporaryDirectory() as folder,patch('s7_full_stack.WORK',Path(folder)):
            stack=s7.Infrastructure('unit-cache')
            stack.directory.mkdir();(stack.directory/'infrastructure.json').write_text(json.dumps({'mysql':3390,'chroma':8090}))
            self.assertEqual(stack.ports(),{'mysql':3390,'chroma':8090,'redis':6379})
            with patch.object(s7,'run_compose',return_value='') as docker:
                stack.compose('config','--services')
                self.assertEqual(docker.call_args.kwargs['env']['S7_REDIS_PORT'],'6379')
                self.assertEqual(docker.call_args.args[:2],('infra','after-sales-s7-unit-cache'))

    def test_up_includes_redis_with_configurable_distinct_port(self):
        with tempfile.TemporaryDirectory() as folder,patch('s7_full_stack.WORK',Path(folder)):
            stack=s7.Infrastructure('unit-cache');stack.directory.mkdir()
            stack.compose=Mock();stack.adopt_checkpoint=Mock();stack.wait_for_chroma=Mock();stack.write_environments=Mock()
            stack.up(mysql_port=3390,chroma_port=8090,redis_port=6390)
            self.assertTrue(all(call.args[-3:]==('mysql','chroma','redis') for call in stack.compose.call_args_list))
            self.assertEqual(stack.ports()['redis'],6390)
            with self.assertRaises(ValueError): s7.validate_ports({'mysql':3390,'chroma':8090,'redis':3390})

    def test_shared_start_preserves_containers_checkpoint_and_saved_ports(self):
        with tempfile.TemporaryDirectory() as folder, patch('s7_full_stack.WORK', Path(folder)):
            stack = s7.Infrastructure('unit-cache')
            stack.directory.mkdir()
            stack.compose = Mock()
            stack.wait_for_chroma = Mock()
            stack.adopt_checkpoint = Mock()
            stack.write_environments = Mock()
            stack.up(redis_port=6390, infrastructure_only=True)
            self.assertIn('--no-recreate', stack.compose.call_args.args)
            stack.adopt_checkpoint.assert_not_called()
            stack.write_environments.assert_not_called()
            stack.compose.reset_mock()
            with self.assertRaisesRegex(ValueError, 'saved ports'):
                stack.up(redis_port=6391, infrastructure_only=True)
            stack.compose.assert_not_called()
            self.assertEqual(stack.ports()['redis'], 6390)
