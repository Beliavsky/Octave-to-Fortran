% complex display formats (checked against Octave 6.2)
z = 3 + 4i
w = 1.5 - 2i
u = 2i
a = abs(z)
v = [1+2i, 3-4i]
m = [1+2i 0.5; -1i 2]
r = roots([1 0 1])
q = roots([1 -3 2])
s = sqrt(-4)
c = conj(z)
t = v'
tt = v.'
e = exp(1i*pi)
y = z * w
disp(z)
fprintf('%f\n', z);
x = num2str(z)
x2 = num2str(1.5-2.25i)
big = 12345.6 + 1i
small = [0.001+1i 1]
neg = -1 - 1i
k = complex(1, 0)
p = real(z) + imag(z)
ang = angle(1i)
f = fft([1 2 3 4])
g = ifft(f)
format long
zl = 1/3 + 2i/3
format short
n = [1+1i; 2-2i]
