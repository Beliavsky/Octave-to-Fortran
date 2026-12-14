% permute and ipermute of 2-D and 3-D arrays; isequal of 3-D arrays
A = reshape(1:24, 2, 3, 4);
B = permute(A, [3 1 2]);
disp(size(B)); disp(B(:, :, 2))
C = ipermute(B, [3 1 2]);
disp(isequal(A, C))
M = magic(3);
disp(permute(M, [2 1]))
v = [1 2 3];
w = permute(v, [2 1]);
disp(size(w))
