% Arithmetic of ranges: Octave keeps r*x and r+x as ranges, computed from the
% changed first element and increment (the last digits show it)
n = 9;
h = 0.1;
x = (1:n) * h;
printf('%.17g\n', x);
theta(1:n) = (2*n-1 : -2 : 1) * pi / (2 * n);
printf('%.17g\n', theta);
y = -1 : 0.3 : 1.1;
z = y * pi;
printf('%.17g\n', z, 2 - z, z + 0.7, -y * h);
for k = 1:2
  if k == 1
    s = h : h/3 : 1;
  else
    s = 1 : -h/7 : 0.8;
  end
  printf('%.17g\n', s * 1.7 + 0.3);
end
v = 3:-1:-4;
printf('%.17g\n', v * h, h + v, (v + 0.1) * 3 - h, [v] * h, v / 3, v' * h, (v * 2 - 1) * h);
t = 0.2 + (0:5) * (1 - 0.2) / 5;
printf('%.17g\n', t);
e = (5:4) * h;
printf('%d\n', numel(e));
one = (7:7) * h;
printf('%.17g\n', one);
q = sum((1:20) * h .* (1:20));
printf('%.17g\n', q);
for r = (1:5) * h
  printf('%.17g\n', r);
end
f = @(u) (1:6) * u;
printf('%.17g\n', f(h));
a = (0:4) * 0.1
b = (1:4) * -1.5
c = -(0:3) + 0.5
d = (0:3) * 1
(1:3) * 0.25
g = 5 - (1:4)
