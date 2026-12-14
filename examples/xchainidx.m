% indexing the value of any expression (Octave): size(A)(1), x(:)(k), f(x)(end)
A = magic(4);
n = size(A)(1); m = size(A)(end); disp([n m])
x = sum(eye(3)(:)); disp(x)
s = sum([1 2; 3 4](:)); disp(s)
v = (1:10)(2:3:end); disp(v)
r = A(2, :)(end); disp(r)
w = sort([3 1 2])(1); disp(w)
z = (A')(1, 2); disp(z)
