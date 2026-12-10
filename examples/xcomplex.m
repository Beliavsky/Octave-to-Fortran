% complex numbers
1;
function r = quad_roots(a, b, c)
  d = sqrt(complex(b^2 - 4*a*c, 0));
  r = [(-b + d) / (2*a); (-b - d) / (2*a)];
end
z = 3 + 4i
w = 1.5 - 2i;
fprintf('|z| = %g, angle = %.4f\n', abs(z), angle(z));
fprintf('real %g, imag %g\n', real(z*w), imag(z*w));
p = z * conj(z)
q = z / w
s = sqrt(-9)
e = exp(1i*pi/3)
v = [1+2i, 3-4i, -1i]
vt = v'
vp = v.'
n = sum(abs(v).^2)
r1 = quad_roots(1, 2, 5)
r2 = quad_roots(1, -3, 2)
pr = roots([1 -6 11 -6]);
fprintf('%.6f\n', pr);
pc = sort(imag(roots([1 0 0 -1])));
fprintf('%.4f\n', pc);
A = [2 1i; -1i 3];
b = [1; 1i];
x = A \ b
res = norm(A*x - b) < 1e-12
fprintf('det(A) = %.4f\n', real(det(A)));
% phasors: sum of two sinusoids of the same frequency
a1 = 2*exp(1i*pi/6);
a2 = 3*exp(-1i*pi/4);
t = a1 + a2;
fprintf('amplitude %.4f, phase %.4f rad\n', abs(t), angle(t));
x8 = [1 2 3 4 4 3 2 1];
X = fft(x8);
X(abs(X) < 1e-12) = 0;
fprintf('%8.4f %8.4f\n', [real(X); imag(X)]);
xr = ifft(X);
fprintf('max |ifft(fft(x)) - x| < 1e-12: %d\n', max(abs(xr - x8)) < 1e-12);
power = abs(fft([1 0 -1 0])).^2
c = zeros(1, 3);
for k = 1:3
  c(k) = (1i)^k;
end
c
num2str(2 - 0.5i)
disp(1 + 1i)
m = [1+1i 2; 3 4-2i] * [1; 1i]
