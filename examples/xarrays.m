% array manipulation
M = [];
for i = 1:3
  for j = 1:4
    M(i, j) = 10*i + j;
  end
end
M
M(:, 2) = []
M(end, :) = []
v = 1:10;
v([2 4]) = []
w = v(min(end, 3):end)
u = unique([3 1 2 3 1])
tf = ismember([1 5 2], [2 3 1])
d = diff([1 4 9 16])
cp = cumprod([1 2 3 4])
x = [1 2 3]';
y = [4 5 6]';
dp_ = x' * y
op = x * y'
e = 2.^(0:4)
P = [1 2; 3 4] .* [5 6; 7 8]
Q = [1 2; 3 4]^2
any(v > 8 & v < 10)
all(v > 0)
s = '';
for k = 1:3
  s = [s, sprintf('%d;', k)];
end
s
r = [x; 7]'
t = [x', 8, 9]
C = [x, y]
D = [1 2 3; x']
for i = 3:-1:1
  fprintf('%d ', i);
end
fprintf('\n');
for i = 1:0
  disp('never');
end
k = 0;
while true
  k = k + 1;
  if k >= 3, break; end
end
k
z = numel(v(v > 4))
[mn, imn] = min([4 2 8 2])
