#!/usr/bin/python
# -*- coding: UTF-8 -*-
# -------------------------------------------------------------------------
# This file is part of the MindStudio project.
# Copyright (c) 2026 Huawei Technologies Co.,Ltd.
#
# MindStudio is licensed under Mulan PSL v2.
# You can use this software according to the terms and conditions of the Mulan PSL v2.
# You may obtain a copy of Mulan PSL v2 at:
#
#          http://license.coscl.org.cn/MulanPSL2
#
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND,
# EITHER EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT,
# MERCHANTABILITY OR FIT FOR A PARTICULAR PURPOSE.
# See the Mulan PSL v2 for more details.
# -------------------------------------------------------------------------

import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path

from mskpp import Chip, Core, set_flag, wait_flag
from mskpp._C import task_schedule
from mskpp.core.aicore import core_type_list
from mskpp.core.chip import event_id_dict, sync_instr_dict
from mskpp.core.metric import Metrics
from mskpp.core.metric.metrics_summary import PipeMetricsSummary
from mskpp.core.trace import Trace


class TestChipCleanup(unittest.TestCase):
    def setUp(self):
        cleanup_stack = ExitStack()
        self.addCleanup(cleanup_stack.close)
        self.work_dir = cleanup_stack.enter_context(tempfile.TemporaryDirectory())
        self.addCleanup(os.chdir, os.getcwd())
        self.addCleanup(self.clear_resources)
        self.clear_resources()
        self.round_index = 0

    @staticmethod
    def clear_resources():
        task_schedule.Schedule().clean()
        Chip.chip_resource_clear()
        Trace().trace_clear()

    def new_chip(self, debug_mode=False):
        self.round_index += 1
        round_dir = Path(self.work_dir) / str(self.round_index)
        round_dir.mkdir()
        os.chdir(round_dir)
        return Chip("Ascend910B1", debug_mode=debug_mode)

    @staticmethod
    def add_flags():
        with Core("aiv0"):
            set_flag("PIPE-MTE2", "PIPE-MTE3", 1)
            wait_flag("PIPE-MTE2", "PIPE-MTE3", 1)

    def assert_resources_cleared(self):
        self.assertEqual(sync_instr_dict, {"SET_FLAG": [], "WAIT_FLAG": []})
        self.assertFalse(event_id_dict)
        self.assertFalse(core_type_list)
        self.assertTrue(Chip.need_instr_log)
        self.assertFalse(Metrics().is_enable)
        self.assertTrue(Metrics().need_instr_log)
        self.assertFalse(PipeMetricsSummary().get_summary())
        self.assertFalse(Trace().is_enable)
        self.assertFalse(Trace().context_before)
        self.assertFalse(Trace().context_after)
        self.assertFalse(Trace().pipe_end_time)
        self.assertFalse(Trace().pipe_vec)

    def assert_next_run_succeeds(self):
        with self.new_chip() as chip:
            chip.enable_trace()
            self.add_flags()
        trace_file = Path(chip.output_dir) / "trace.json"
        with trace_file.open(encoding="utf-8") as stream:
            events = json.load(stream)["traceEvents"]
        flag_names = [event["name"] for event in events if event["ph"] == "X"]
        self.assertCountEqual(flag_names, ["SET_FLAG", "WAIT_FLAG"])
        self.assert_resources_cleared()

    def test_normal_exit(self):
        with self.new_chip() as chip:
            chip.enable_trace()
            chip.enable_metrics()
            chip.disable_instr_log()
            self.add_flags()
        self.assertTrue((Path(chip.output_dir) / "trace.json").is_file())
        self.assertTrue((Path(chip.output_dir) / "Pipe_statistic.csv").is_file())
        self.assert_resources_cleared()
        self.assert_next_run_succeeds()

    def test_debug_exit(self):
        with self.new_chip(debug_mode=True) as chip:
            chip.enable_trace()
            chip.enable_metrics()
            chip.disable_instr_log()
            self.add_flags()
        self.assertFalse((Path(chip.output_dir) / "trace.json").exists())
        self.assert_resources_cleared()
        self.assert_next_run_succeeds()

    def test_failed_pre_check(self):
        with self.new_chip() as chip:
            chip.enable_trace()
            chip.enable_metrics()
            with Core("aiv0"):
                set_flag("PIPE-MTE2", "PIPE-MTE3", 1)
        self.assertFalse((Path(chip.output_dir) / "trace.json").exists())
        self.assert_resources_cleared()
        self.assert_next_run_succeeds()

    def test_failed_schedule(self):
        with self.assertRaisesRegex(RuntimeError, "Task failed to run"):
            with self.new_chip() as chip:
                chip.enable_trace()
                chip.enable_metrics()
                with Core("aiv0"):
                    wait_flag("PIPE-MTE2", "PIPE-MTE3", 1)
        self.assert_resources_cleared()
        self.assert_next_run_succeeds()

    def test_failed_trace_output(self):
        with self.assertRaisesRegex(Exception, "already exists"):
            with self.new_chip() as chip:
                chip.enable_trace()
                chip.enable_metrics()
                self.add_flags()
                (Path(chip.output_dir) / "trace.json").touch()
        self.assert_resources_cleared()
        self.assert_next_run_succeeds()

    def test_failed_metrics_output(self):
        with self.assertRaisesRegex(Exception, "already exists"):
            with self.new_chip() as chip:
                chip.enable_metrics()
                self.add_flags()
                (Path(chip.output_dir) / "instruction_cycle_consumption.html").touch()
        self.assert_resources_cleared()
        self.assert_next_run_succeeds()

    def test_body_exception(self):
        with self.assertRaisesRegex(ValueError, "simulation body failed"):
            with self.new_chip() as chip:
                chip.enable_trace()
                self.add_flags()
                raise ValueError("simulation body failed")
        self.assert_resources_cleared()
        self.assert_next_run_succeeds()


if __name__ == '__main__':
    unittest.main()
