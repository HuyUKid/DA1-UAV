"""Service split tests; no MAVSDK connection or flight actuation."""
import ast
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pi'))

from control.config_manager import RuntimeConfig
from control.protocol import parse_control
from control.command_router import ControlRouter
from control.service import RecentCommandIds
from flight.commands import FlightCommandRouter
from flight.service import build_parser as build_flight_parser
from flight.service import main as flight_service_main
from flight.client import build_request
from ipc.client import RpcClient
from ipc.server import RpcServer
from ipc.messages import encode, receive_line
from observability.event_log import EventLog
from observability.metrics import HostMetrics


LEGACY = ('c:spd:0.5;c:height:3;c:startlat:47.3977760;'
          'c:startlong:8.5456050;c:endlat:47.3978100;'
          'c:endlong:8.5456500;')
MULTI = ('c:spd:0.5;c:height:3;c:startlat:21.0285110;c:startlong:105.8544440;'
         'c:wpcount:2;c:wp1lat:21.0450000;c:wp1long:105.8800000;'
         'c:wp2lat:21.0532450;c:wp2long:105.8927780;'
         'c:endlat:21.0573670;c:endlong:105.8991670;')
PI_ROOT = Path(__file__).resolve().parents[1] / 'pi'
SYSTEMD_ROOT = Path(__file__).resolve().parents[1] / 'systemd'


class LayoutBoundaryTests(unittest.TestCase):
    def test_flight_service_default_mission_speed_is_one_metre(self):
        self.assertEqual(build_flight_parser().parse_args([]).gps_max_speed, 1.0)

    def test_invalid_flight_service_configuration_is_rejected_before_connection(self):
        for args in (['--system-id', '0'], ['--system-id', '256'],
                     ['--height', '0.5', '--z-tolerance', '0.6']):
            with self.subTest(args=args), patch('flight.service.GpsMissionControl') as factory, \
                    patch('sys.stderr'):
                with self.assertRaises(SystemExit) as error:
                    flight_service_main(args)
                self.assertEqual(error.exception.code, 2)
                factory.assert_not_called()

    def _imports(self, path):
        tree = ast.parse(path.read_text(), filename=str(path))
        names = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.append(node.module)
        return names

    def test_required_two_service_layout_exists(self):
        expected = {
            'console.py', 'control/service.py', 'control/mqtt_client.py',
            'control/protocol.py', 'control/command_router.py',
            'control/config_manager.py', 'flight/service.py',
            'flight/commands.py', 'flight/pixhawk.py',
            'flight/offboard_control.py', 'flight/gps_mission.py',
            'ipc/client.py', 'ipc/server.py', 'ipc/messages.py',
            'observability/event_log.py', 'observability/metrics.py',
            'observability/export_logs.py',
            'config/defaults.json', 'config/schema.json',
        }
        missing = sorted(item for item in expected if not (PI_ROOT / item).is_file())
        self.assertEqual(missing, [])

    def test_control_never_imports_flight_or_mavsdk(self):
        imports = {name for path in (PI_ROOT / 'control').glob('*.py')
                   for name in self._imports(path)}
        self.assertFalse(any(name == 'flight' or name.startswith('flight.')
                             or name == 'mavsdk' or name.startswith('mavsdk.')
                             for name in imports), imports)

    def test_flight_never_imports_control_or_mqtt(self):
        imports = {name for path in (PI_ROOT / 'flight').glob('*.py')
                   for name in self._imports(path)}
        self.assertFalse(any(name == 'control' or name.startswith('control.')
                             or name == 'paho' or name.startswith('paho.')
                             for name in imports), imports)

    def test_engineering_console_does_not_open_mqtt(self):
        imports = self._imports(PI_ROOT / 'console.py')
        self.assertFalse(any(name == 'paho' or name.startswith('paho.')
                             or name.startswith('control.') for name in imports), imports)

    def test_local_client_does_not_open_mqtt_or_mavsdk(self):
        imports = self._imports(PI_ROOT / 'flight/client.py')
        self.assertFalse(any(name == 'paho' or name.startswith('paho.')
                             or name == 'mavsdk' or name.startswith('mavsdk.')
                             or name.startswith('control.') for name in imports), imports)

    def test_mqtt_uses_only_control_command_topic_without_v2_namespace(self):
        mqtt_source = ''.join((PI_ROOT / relative).read_text() for relative in (
            'control/service.py', 'control/mqtt_client.py', 'control/protocol.py'))
        self.assertNotIn('/v2/', mqtt_source)
        self.assertNotIn('allow-legacy-start', mqtt_source)
        self.assertIn("control_topic = f'{base}/control'", mqtt_source)
        self.assertNotIn('client.publish(', mqtt_source)
        self.assertNotIn('will_set(', mqtt_source)

    def test_only_two_system_services_use_current_entry_points(self):
        units = sorted(path.name for path in SYSTEMD_ROOT.glob('*.service'))
        self.assertEqual(units, ['uav-control.service', 'uav-flight.service'])
        control = (SYSTEMD_ROOT / 'uav-control.service').read_text()
        flight = (SYSTEMD_ROOT / 'uav-flight.service').read_text()
        self.assertIn('pi/control/service.py', control)
        self.assertIn('--flight-socket /tmp/uav-flight.sock', control)
        self.assertIn('pi/flight/service.py', flight)
        self.assertIn('--socket /tmp/uav-flight.sock', flight)
        self.assertNotIn('--enable-actuation', flight)

    def test_gateway_reader_and_service_defaults_use_the_same_socket(self):
        gateway = PI_ROOT.parents[1] / 'uav-gateway-review' / 'telemetry_reading.py'
        if not gateway.is_file():
            self.skipTest('Gateway snapshot is not present in a controller-only copy')
        tree = ast.parse(gateway.read_text(encoding='utf-8'))
        socket_path = next(node.value.value for node in tree.body
                           if isinstance(node, ast.Assign)
                           and any(isinstance(target, ast.Name) and target.id == 'FLIGHT_SOCKET'
                                   for target in node.targets))
        self.assertEqual(build_flight_parser().parse_args([]).socket, socket_path)
        for name in ('uav-flight.service', 'uav-control.service'):
            self.assertIn(socket_path, (SYSTEMD_ROOT / name).read_text())


class ProtocolTests(unittest.TestCase):
    def test_twenty_metre_speed_reaches_single_and_multi_point_commands(self):
        for payload in (LEGACY, MULTI):
            with self.subTest(payload=payload):
                command = parse_control(payload.replace('spd:0.5', 'spd:20'))
                self.assertEqual(command['params']['speed_m_s'], 20.0)

    def test_three_and_four_point_web_payloads_preserve_order(self):
        for count in (1, 2):
            payload = MULTI if count == 2 else MULTI.replace('wpcount:2', 'wpcount:1').replace(
                'c:wp2lat:21.0532450;c:wp2long:105.8927780;', '')
            with self.subTest(count=count):
                command = parse_control(payload)
                points = command['params']['intermediate_waypoints']
                self.assertEqual(len(points), count)
                self.assertEqual(points[0], {'lat_deg': 21.045, 'lon_deg': 105.88})
                if count == 2:
                    self.assertEqual(points[1], {'lat_deg': 21.053245, 'lon_deg': 105.892778})
                reversed_fields = ';'.join(reversed(payload[:-1].split(';'))) + ';'
                self.assertEqual(parse_control(reversed_fields)['params'], command['params'])

    def test_waypoint_bundle_rejects_missing_extra_duplicate_and_nonfinite_fields(self):
        for payload in (
                MULTI.replace('c:wpcount:2;', ''),
                MULTI.replace('c:wp2lat:21.0532450;', ''),
                MULTI.replace('wpcount:2', 'wpcount:1'),
                MULTI.replace('wpcount:2', 'wpcount:1.5'),
                MULTI.replace('wpcount:2', 'wpcount:49'),
                MULTI.replace('wpcount:2', 'wpcount:-1'),
                MULTI.replace('wp2lat:21.0532450', 'wp3lat:21.0532450'),
                MULTI.replace('wp2lat:21.0532450', 'wp2lat:nan'),
                MULTI.replace('wp2long:105.8927780', 'wp2long:181'),
                MULTI + 'c:wp1lat:21.045;',
                MULTI.replace('spd:0.5', 'spd:20.1')):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                parse_control(payload)

    def test_zero_intermediates_and_maximum_waypoint_count(self):
        self.assertEqual(parse_control(LEGACY + 'c:wpcount:0;')['params']['intermediate_waypoints'], [])
        payload = LEGACY + 'c:wpcount:48;' + ''.join(
            f'c:wp{i}lat:10;c:wp{i}long:106;' for i in range(1, 49))
        self.assertEqual(len(parse_control(payload)['params']['intermediate_waypoints']), 48)

    def test_web_control_becomes_one_atomic_gps_start(self):
        command = parse_control(LEGACY)
        self.assertEqual(command['type'], 'gps_start')
        self.assertEqual(command['params']['a']['lat_deg'], 47.397776)
        self.assertEqual(command['params']['b']['lon_deg'], 8.54565)
        self.assertEqual(command['params']['height_above_launch_m'], 3.0)
        self.assertNotEqual(command['command_id'], parse_control(LEGACY)['command_id'])

    def test_control_requires_exactly_six_fields(self):
        with self.assertRaisesRegex(ValueError, 'exactly six fields'):
            parse_control(b'c:spd:0.5;')

    def test_each_web_button_maps_to_existing_flight_operation(self):
        expected = {'d:arm': 'arm', 'd:takeoff': 'takeoff',
                    'd:pause': 'pause', 'd:resume': 'resume',
                    'd:rtl': 'return_home', 'd:land': 'land',
                    'd:abort': 'cancel'}
        for payload, kind in expected.items():
            with self.subTest(payload=payload):
                first = parse_control(payload.encode())
                again = parse_control(payload.encode())
                self.assertEqual(first['type'], kind)
                self.assertEqual(first['params'], {})
                self.assertNotEqual(first['command_id'], again['command_id'])
                self.assertEqual(parse_control(payload + ';')['type'], kind)

    def test_unknown_web_button_is_rejected(self):
        for payload in ('d:fly', 'd:disarm', 'd:kill', 'd:rtl-now',
                        'd:takeoff;d:arm', 'd:arm:1', 'd:takeoff:3'):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                parse_control(payload)

    def test_recent_command_ids_are_bounded_and_reject_duplicates(self):
        recent = RecentCommandIds(capacity=2)
        self.assertTrue(recent.add_if_new('a'))
        self.assertFalse(recent.add_if_new('a'))
        self.assertTrue(recent.add_if_new('b'))
        self.assertTrue(recent.add_if_new('c'))
        self.assertTrue(recent.add_if_new('a'))


class IpcTests(unittest.TestCase):
    def test_json_line_transport_round_trip(self):
        class Connection:
            def __init__(self, chunks):
                self.chunks = iter(chunks)

            def recv(self, _):
                return next(self.chunks, b'')

        encoded = encode({'op': 'status'})
        self.assertEqual(receive_line(Connection([encoded[:3], encoded[3:]])),
                         {'op': 'status'})

    def test_unix_socket_round_trip_and_single_owner(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'flight.sock'
            with RpcServer(path, lambda request: {'ok': True, 'op': request['op']}) as server:
                with self.assertRaisesRegex(RuntimeError, 'Another flight service'):
                    RpcServer(path, lambda _: {})
                worker = threading.Thread(target=lambda: (server.poll(2), server.poll(2)))
                worker.start()
                response = RpcClient(path).request({'op': 'status'})
                worker.join(timeout=2)
                self.assertFalse(worker.is_alive())
            self.assertEqual(response, {'ok': True, 'op': 'status'})
            self.assertFalse(path.exists())


class FlightRouterTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.events = EventLog(self.temporary.name, 'flight-test')
        self.addCleanup(self.events.close)
        self.controller = Mock()
        self.controller.status.return_value = {'phase': 'GPS_STARTING'}
        self.router = FlightCommandRouter(self.controller, self.events)

    def test_web_gps_start_plans_then_starts(self):
        self.controller.gps_plan.return_value = {'leg_m': 5.0}
        command = parse_control(LEGACY)
        result = self.router.handle({'op': 'command', 'command': command})
        self.assertTrue(result['ok'])
        self.controller.gps_plan.assert_called_once_with(
            47.397776, 8.545605, 47.39781, 8.54565, 3.0, 0.5)
        self.controller.gps_start.assert_called_once_with()

    def test_web_multi_point_dispatch_passes_all_intermediates(self):
        self.controller.gps_plan.return_value = {'waypoint_count': 4}
        command = parse_control(MULTI)
        self.assertTrue(self.router.handle({'op': 'command', 'command': command})['ok'])
        self.controller.gps_plan.assert_called_once_with(
            21.028511, 105.854444, 21.057367, 105.899167, 3.0, 0.5,
            [{'lat_deg': 21.045, 'lon_deg': 105.88},
             {'lat_deg': 21.053245, 'lon_deg': 105.892778}])
        self.controller.gps_start.assert_called_once_with()

    def test_local_xy_fly_is_not_exposed_to_web(self):
        with self.assertRaisesRegex(ValueError, 'Unsupported web flight'):
            self.router.handle({'op': 'command', 'command': {
                'type': 'fly', 'command_id': 'x', 'mission_id': 'm', 'params': {}}})
        self.controller.fly.assert_not_called()

    def test_web_disarm_is_not_exposed_and_local_disarm_needs_confirmation(self):
        command = {'type': 'disarm', 'command_id': 'x', 'mission_id': 'm', 'params': {}}
        with self.assertRaisesRegex(ValueError, 'Unsupported web flight'):
            self.router.handle({'op': 'command', 'command': command})
        with self.assertRaisesRegex(ValueError, 'confirm_force'):
            self.router.handle({'op': 'local_command', 'command': command})
        self.controller.disarm.assert_not_called()

    def test_local_gps_plan_and_start_are_separate_operations(self):
        self.controller.gps_plan.return_value = {'leg_m': 12.0}
        plan_request = build_request('gps-plan 10 106 10.001 106.002 3 0.4')
        result = self.router.handle(plan_request)
        self.assertTrue(result['ok'])
        self.assertEqual(result['result']['plan']['leg_m'], 12.0)
        self.controller.gps_plan.assert_called_once_with(10.0, 106.0, 10.001, 106.002, 3.0, 0.4)
        self.controller.gps_start.assert_not_called()
        self.router.handle(build_request('gps-start'))
        self.controller.gps_start.assert_called_once_with()
        self.assertEqual(self.controller.gps_plan.call_count, 1)

    def test_local_arm_takeoff_and_fly_dispatch(self):
        for line, method in [('arm', 'arm'), ('takeoff', 'takeoff'), ('fly -4 5', 'fly')]:
            with self.subTest(line=line):
                request = build_request(line)
                self.assertEqual(request['op'], 'local_command')
                self.assertTrue(self.router.handle(request)['ok'])
                getattr(self.controller, method).assert_called_once()
        self.controller.fly.assert_called_once_with(-4.0, 5.0)

    def test_local_command_rejects_missing_fly_coordinates(self):
        with self.assertRaisesRegex(ValueError, 'north_m and east_m'):
            self.router.handle({'op': 'local_command', 'command': {
                'type': 'fly', 'command_id': 'x', 'params': {}}})
        self.controller.fly.assert_not_called()

    def test_flight_debug_set_is_local_ipc_not_flight_actuation(self):
        response = self.router.handle({'op': 'debug_set', 'params': {
            'module': 'flight', 'level': 'DEBUG', 'duration_s': 5}})
        self.assertTrue(response['ok'])
        self.controller.gps_start.assert_not_called()

    def test_land_remains_accepted_when_followup_status_fails(self):
        self.controller.status.side_effect = RuntimeError('telemetry temporarily unavailable')
        result = self.router.handle({'op': 'command', 'command': {
            'type': 'land', 'command_id': 'land-1', 'mission_id': 'm', 'params': {}}})
        self.assertTrue(result['ok'])
        self.assertIsNone(result['status'])
        self.controller.land.assert_called_once_with()


class ControlRouterTests(unittest.TestCase):
    def test_web_control_payload_crosses_ipc_to_gps_controller(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            controller = Mock()
            controller.gps_plan.return_value = {'leg_m': 5.0}
            controller.status.return_value = {'phase': 'GPS_STARTING'}
            with EventLog(root, 'flight-test') as flight_log:
                flight_router = FlightCommandRouter(controller, flight_log)
                socket_path = root / 'flight.sock'
                with RpcServer(socket_path, flight_router.handle) as server:
                    worker = threading.Thread(target=server.poll, kwargs={'timeout': 2})
                    worker.start()
                    control_router = ControlRouter(RpcClient(socket_path))
                    result = control_router.dispatch(parse_control(LEGACY))
                    worker.join(timeout=2)
                self.assertTrue(result['ok'])
                self.assertFalse(worker.is_alive())
                controller.gps_plan.assert_called_once()
                controller.gps_start.assert_called_once()

    def test_only_supported_web_commands_are_forwarded(self):
        flight = Mock()
        flight.request.return_value = {'ok': True}
        router = ControlRouter(flight)
        command = parse_control(LEGACY)
        self.assertTrue(router.dispatch(command)['ok'])
        flight.request.assert_called_once()
        with self.assertRaisesRegex(ValueError, 'Unsupported web command'):
            router.dispatch(dict(command, type='camera_status'))
        flight.request.assert_called_once()

    def test_web_buttons_reach_flight_controller_through_ipc(self):
        mapping = {'d:arm': 'arm', 'd:takeoff': 'takeoff',
                   'd:pause': 'pause', 'd:resume': 'resume',
                   'd:rtl': 'return_home', 'd:land': 'land',
                   'd:abort': 'cancel'}
        for payload, method in mapping.items():
            with self.subTest(payload=payload), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                controller = Mock()
                controller.status.return_value = {'phase': 'HOLD'}
                with EventLog(root, 'flight-test') as flight_log:
                    flight_router = FlightCommandRouter(controller, flight_log)
                    socket_path = root / 'flight.sock'
                    with RpcServer(socket_path, flight_router.handle) as server:
                        worker = threading.Thread(target=server.poll, kwargs={'timeout': 2})
                        worker.start()
                        result = ControlRouter(RpcClient(socket_path)).dispatch(
                            parse_control(payload))
                        worker.join(timeout=2)
                    self.assertTrue(result['ok'])
                    self.assertFalse(worker.is_alive())
                    getattr(controller, method).assert_called_once_with()

    def test_local_client_and_web_use_the_same_flight_service_socket(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            controller = Mock()
            controller.status.return_value = {'phase': 'HOLD'}
            with EventLog(root, 'flight-test') as flight_log:
                flight_router = FlightCommandRouter(controller, flight_log)
                socket_path = root / 'flight.sock'
                with RpcServer(socket_path, flight_router.handle) as server:
                    worker = threading.Thread(target=lambda: (server.poll(2), server.poll(2)))
                    worker.start()
                    client = RpcClient(socket_path)
                    local_result = client.request(build_request('fly 1,2'))
                    web_result = ControlRouter(client).dispatch(parse_control('d:land'))
                    worker.join(timeout=2)
                self.assertFalse(worker.is_alive())
                self.assertTrue(local_result['ok'])
                self.assertTrue(web_result['ok'])
                controller.fly.assert_called_once_with(1.0, 2.0)
                controller.land.assert_called_once_with()


class LocalClientTests(unittest.TestCase):
    def test_client_parses_all_engineering_command_shapes(self):
        for line, kind in [('arm', 'arm'), ('takeoff', 'takeoff'),
                           ('fly 1 2', 'fly'), ('fly 1,2', 'fly'),
                           ('gps-plan 10 106 10.001 106.002 3 0.4', 'gps_plan'),
                           ('gps-start', 'gps_start'), ('return-height', 'return_height')]:
            with self.subTest(line=line):
                self.assertEqual(build_request(line)['command']['type'], kind)
        self.assertEqual(build_request('status'), {'op': 'status'})

    def test_client_rejects_nonfinite_and_malformed_coordinates(self):
        for line in ('fly nan 1', 'fly 1', 'gps-plan 10 106 11 107 inf 0.4',
                     'gps-plan 10 106 11 107 3', 'takeoff now'):
            with self.subTest(line=line), self.assertRaises(ValueError):
                build_request(line)

    def test_invalid_config_does_not_change_runtime_values(self):
        with tempfile.TemporaryDirectory() as temporary:
            config = RuntimeConfig(Path(temporary) / 'config.json')
            before = json.loads(json.dumps(config.values))
            with self.assertRaisesRegex(ValueError, 'health_interval_s'):
                config.update({'state_interval_s': 2, 'health_interval_s': float('nan')})
            self.assertEqual(config.values, before)
            self.assertFalse(config.path.exists())

    def test_runtime_config_rejects_boolean_and_text_numbers_like_its_schema(self):
        with tempfile.TemporaryDirectory() as temporary:
            config = RuntimeConfig(Path(temporary) / 'config.json')
            before = dict(config.values)
            for key in ('state_interval_s', 'health_interval_s'):
                for value in (True, False, '5'):
                    with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                        config.update({key: value})
                    self.assertEqual(config.values, before)
                    self.assertFalse(config.path.exists())

class ObservabilityTests(unittest.TestCase):
    def test_event_log_is_jsonl_and_host_metrics_have_required_columns(self):
        with tempfile.TemporaryDirectory() as temporary:
            with EventLog(temporary, 'test') as events:
                path = events.path
                events.write('TEST', 'hello', command_id='c1')
            record = json.loads(path.read_text().splitlines()[0])
            self.assertEqual(record['event'], 'TEST')
            self.assertIn('boot_id', record)
            metrics = HostMetrics().snapshot(temporary)
            self.assertIn('cpu_percent', metrics)
            self.assertIn('memory', metrics)
            self.assertIn('swap_used_bytes', metrics['memory'])
            self.assertIn('disk', metrics)
            self.assertIn('used_bytes', metrics['disk'])
            self.assertIn('boot_id', metrics)
            self.assertIn('temperature_c', metrics)

    def test_debug_expires_without_disabling_important_events(self):
        with tempfile.TemporaryDirectory() as temporary:
            with EventLog(temporary, 'debug-test') as events:
                with patch('observability.event_log.time.monotonic', return_value=100):
                    events.set_debug('mqtt', True, 2)
                    self.assertIsNotNone(events.debug('mqtt', 'PACKET', 'accepted'))
                with patch('observability.event_log.time.monotonic', return_value=103):
                    self.assertIsNone(events.debug('mqtt', 'PACKET', 'expired'))
                    events.write('LAND_REQUESTED', 'land remains logged')
                records = [json.loads(line) for line in events.path.read_text().splitlines()]
                self.assertIn('LAND_REQUESTED', [item['event'] for item in records])


if __name__ == '__main__':
    unittest.main()
