% basic scalars, vectors, matrices and display
x = 5
y = 3.14159;
y
z = x / 2
n = int32(7);
v = [1 2 3]
w = v * 2.5
c = v'
A = [1 2; 3 4]
B = A'
s = sum(v)
m = mean(w)
t = 'hello';
disp(t)
fprintf('%d squared is %d\n', x, x^2);
fprintf('%5.2f|%-6s|%e\n', y, 'ab', 12345.678);
for i = 1:3
  fprintf('i = %d\n', i);
end
k = 0;
while k < 3
  k = k + 1;
end
disp(k)
if x > 3 && y < 4
  disp('both true')
elseif x > 3
  disp('only x')
else
  disp('neither')
end
q = A * [1; 1]
r = A \ [5; 11]
p = v.^2
fprintf('det(A) = %.4f\n', det(A));
e1 = exp(1)
