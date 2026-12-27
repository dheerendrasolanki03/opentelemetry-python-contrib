# Copyright The OpenTelemetry Authors
# SPDX-License-Identifier: Apache-2.0
import asyncio
from unittest.mock import patch

# pylint: disable=no-name-in-module
from opentelemetry.instrumentation.asyncio import AsyncioInstrumentor
from opentelemetry.instrumentation.asyncio.environment_variables import (
    OTEL_PYTHON_ASYNCIO_COROUTINE_NAMES_TO_TRACE,
)
from opentelemetry.test.test_base import TestBase
from opentelemetry.trace import NoOpTracerProvider, get_tracer

from .common_test_func import factorial


class TestAsyncioCreateTask(TestBase):
    @patch.dict("os.environ", {OTEL_PYTHON_ASYNCIO_COROUTINE_NAMES_TO_TRACE: "sleep"})
    def setUp(self):
        super().setUp()
        AsyncioInstrumentor().instrument()
        self._tracer = get_tracer(
            __name__,
        )

    def tearDown(self):
        super().tearDown()
        AsyncioInstrumentor().uninstrument()

    def test_asyncio_create_task(self):
        async def async_func():
            await asyncio.create_task(asyncio.sleep(0))
            await asyncio.create_task(factorial(3))

        asyncio.run(async_func())
        spans = self.memory_exporter.get_finished_spans()

        self.assertEqual(len(spans), 1)
        self.assertEqual(spans[0].name, "asyncio coro-sleep")


class TestAsyncioCreateTaskNoOpTracerProvider(TestBase):
    @patch.dict(
        "os.environ",
        {OTEL_PYTHON_ASYNCIO_COROUTINE_NAMES_TO_TRACE: "factorial,fail,wait"},
    )
    def setUp(self) -> None:
        super().setUp()
        instrumentor = AsyncioInstrumentor()
        instrumentor.instrument(tracer_provider=NoOpTracerProvider())
        self.addCleanup(instrumentor.uninstrument)

    def assert_task_telemetry(self, name: str, state: str) -> None:
        self.assertEqual(self.memory_exporter.get_finished_spans(), ())
        metrics = self.get_sorted_metrics("opentelemetry.instrumentation.asyncio")
        self.assertEqual(
            [metric.name for metric in metrics],
            ["asyncio.process.created", "asyncio.process.duration"],
        )
        created, duration = metrics
        expected = {"type": "coroutine", "name": name, "state": state}
        for metric in metrics:
            self.assertEqual(len(metric.data.data_points), 1)
            self.assertEqual(metric.data.data_points[0].attributes, expected)
        self.assertEqual(created.data.data_points[0].value, 1)
        self.assertEqual(duration.data.data_points[0].count, 1)

    def test_task_result(self) -> None:
        async def run() -> int:
            return await asyncio.create_task(factorial(3))

        self.assertEqual(asyncio.run(run()), 6)
        self.assert_task_telemetry("factorial", "finished")

    def test_task_exception(self) -> None:
        error = ValueError("task failed")

        async def fail() -> None:
            raise error

        async def run() -> None:
            with self.assertRaises(ValueError) as raised:
                await asyncio.create_task(fail())
            self.assertIs(raised.exception, error)

        asyncio.run(run())
        self.assert_task_telemetry("fail", "exception")

    def test_task_cancellation(self) -> None:
        async def run() -> None:
            started = asyncio.Event()

            async def wait() -> None:
                started.set()
                await asyncio.Event().wait()

            task = asyncio.create_task(wait())
            await started.wait()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertTrue(task.cancelled())

        asyncio.run(run())
        self.assert_task_telemetry("wait", "cancelled")
