% sieve of Eratosthenes, gcd, fibonacci
n = 50;
is_p = true(1, n);
is_p(1) = false;
for i = 2:floor(sqrt(n))
  if is_p(i)
    is_p(i*i:i:n) = false;
  end
end
p = find(is_p)
isequal(p, primes(n))
fib = zeros(1, 10);
fib(1) = 1; fib(2) = 1;
for k = 3:10
  fib(k) = fib(k-1) + fib(k-2);
end
disp(fib)
a = 48; b = 18;
while b ~= 0
  [a, b] = deal(b, mod(a, b));
end
fprintf('gcd(48,18) = %d = %d\n', a, gcd(48, 18));
count = 0;
for k = 1:100
  if mod(k, 3) == 0 || mod(k, 5) == 0
    count = count + 1;
  end
end
count
