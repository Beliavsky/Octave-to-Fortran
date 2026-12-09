% assorted features
1;
function M = magic4()
  M = [16 2 3 13; 5 11 10 8; 9 7 6 12; 4 14 15 1];
end
function y = format_test(x)
  format long
  y = x
  format short
  y
end
A = magic4();
disp(A)
fprintf('row sums: %s\n', num2str(sum(A, 2)'));
fprintf('col sums: %s\n', num2str(sum(A)));
[m, i] = max([3 9 2 9]);
fprintf('max %d at %d\n', m, i);
[s, k] = sort([3 1 2], 'descend')
x = 0:0.25:1
y = linspace(0, 1, 5);
fprintf('%.2f ', y); fprintf('\n');
cs = cumsum(1:5)
B = A(2:3, [1 4])
r = A(2, :)
col = A(:, end)
A(1, 1) = 100;
disp(A(1, :))
mask = A > 10
cnt = sum(mask(:))
switch cnt
  case 6
    disp('six')
  case {7, 8}
    disp('seven or eight')
  otherwise
    disp('other')
end
str = 'world';
switch str
  case 'hello'
    disp('greeting')
  case 'world'
    disp('planet')
end
n = 0;
do
  n++;
until n >= 4
disp(n)
total = 0;
for v = [10 20 30]
  if v == 20
    continue
  end
  total += v;
end
total
msg = ['total is ', num2str(total)]
z = zeros(2, 3)
o = ones(1, 3)
I = eye(3);
disp(I(2, :))
w = repmat([1 2], 1, 3)
f = format_test(pi);
big = 123456.789
small = 0.000123
v2 = [1.5 -2.25 3]
v3 = [1e-3 1]
isempty([])
numel(A)
[nr, nc] = size(A)
abs(-3:3)
mod(-7, 3)
rem(-7, 3)
