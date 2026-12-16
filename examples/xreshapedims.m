% reshape(x, size(v)) with v a vector, and reshape(x, d) with d a vector of dimensions
t = [3 1 2 5 4 6];
j = [10 20 30 40 50 60];
u = reshape(j(t), size(t)); disp(u)
c = t'; v = reshape(j(c), size(c)); disp(v')
d = [2 3]; m = reshape(1:6, d); disp(m)
