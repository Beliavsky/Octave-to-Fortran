% a temporary reused in a loop for values of different classes (a complex row, then
% an index); [m, k] = max/min of complex vectors; complex 1x1 products of vectors;
% a lambda whose parameter has the name of a renamed variable
A = [1+1i 2 3; 4 5-2i 6; 7 8 9i];
L = A; Pv = 1:3;
for k = 1:2
  temp = L(k+1, 1:k);
  L(k+1, 1:k) = L(k, 1:k);
  L(k, 1:k) = temp;
  temp = Pv(k+1);
  Pv(k+1) = Pv(k);
  Pv(k) = temp;
end
disp(L); disp(Pv); disp(A(Pv, Pv)(1, 1))
v = [1+2i, -3, 2-2i, 3i, 0.5];
[m, k] = max(v); disp(m); disp(k)
[m, k] = min(v); disp(m); disp(k)
a = [1+1i; 2; 3-1i]; b = [2i; 1; 1];
disp(a(2:2) * b(1:1))
for i = 1:2
  yh = i;
  yh = fzero(@(yh) yh^2 - 2*i, yh);
  fprintf('%.6f\n', yh);
end
