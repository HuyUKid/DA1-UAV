"""A partial local request must not monopolize the Flight Service thread."""
import json
from pathlib import Path
import socket
import sys
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pi'))
from ipc.messages import receive_line
from ipc.server import RpcServer


class IpcDeadlineTests(unittest.TestCase):
    def test_progress_does_not_extend_the_total_read_deadline(self):
        connection = Mock()
        connection.recv.side_effect = [b'{', b'"op"']
        with patch('ipc.messages.time.monotonic', side_effect=[10.0, 10.0, 10.15, 10.25]):
            with self.assertRaises(TimeoutError):
                receive_line(connection, timeout=0.2)
        self.assertEqual(connection.recv.call_count, 2)

    def test_partial_request_times_out_and_the_next_command_is_processed(self):
        server = RpcServer.__new__(RpcServer)
        server.socket = Mock()
        server.handler = Mock(return_value={'ok': True})
        first_server, first_client = socket.socketpair()
        next_server, next_client = socket.socketpair()
        for connection in (first_server, first_client, next_server, next_client):
            self.addCleanup(connection.close)
        first_client.settimeout(2)
        next_client.settimeout(2)
        server.socket.accept.side_effect = [(first_server, None), (next_server, None)]
        first_client.sendall(b'{"op":')
        # A separate timeout releases the old implementation without hanging
        # the test. The application must set its own, shorter read deadline.
        first_server.settimeout(0.5)
        started = time.monotonic()
        self.assertTrue(server.poll())
        self.assertLess(time.monotonic() - started, 0.45)
        response = json.loads(first_client.recv(4096))
        self.assertFalse(response['ok'])
        self.assertEqual(response['error_type'], 'TimeoutError')
        server.handler.assert_not_called()
        next_client.sendall(b'{"op":"status"}\n')
        self.assertTrue(server.poll())
        self.assertTrue(json.loads(next_client.recv(4096))['ok'])
        server.handler.assert_called_once_with({'op': 'status'})

    def test_reply_timeout_does_not_escape_the_server_poll(self):
        server = RpcServer.__new__(RpcServer)
        connection = Mock()
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        connection.sendall.side_effect = TimeoutError('client is not reading')
        server.socket = Mock()
        server.socket.accept.return_value = (connection, None)
        server.handler = Mock(return_value={'ok': True})
        with patch('ipc.server.receive_line', return_value={'op': 'status'}):
            self.assertTrue(server.poll())


if __name__ == '__main__':
    unittest.main()
