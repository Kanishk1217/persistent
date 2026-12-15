import time

from fib import fib

start = time.perf_counter()
fib(27)
print(time.perf_counter() - start)
