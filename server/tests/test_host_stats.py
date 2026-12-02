import unittest

from app.host_stats import parse_cpu, parse_memory, parse_network


class HostStatsTests(unittest.TestCase):
    def test_cpu_counts_idle_and_iowait(self):
        idle, total = parse_cpu("cpu  10 20 30 40 5 0 0 0 0 0\ncpu0 1 0 0 0 0 0 0 0 0 0\n")
        self.assertEqual(idle, 45)
        self.assertEqual(total, 105)

    def test_memory_uses_available(self):
        used, total = parse_memory("MemTotal: 1000 kB\nMemFree: 100 kB\nMemAvailable: 400 kB\n")
        self.assertEqual(total, 1000 * 1024)
        self.assertEqual(used, 600 * 1024)

    def test_network_skips_loopback(self):
        text = (
            "Inter-|   Receive                                                |  Transmit\n"
            " face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed\n"
            "    lo: 9 0 0 0 0 0 0 0 8 0 0 0 0 0 0 0\n"
            "  eth0: 100 1 0 0 0 0 0 0 250 1 0 0 0 0 0 0\n"
        )
        self.assertEqual(parse_network(text), (100, 250))
