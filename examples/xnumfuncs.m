% interp2, vecnorm, null, orth, idivide and nchoosek of a vector
z = interp2([1 2; 3 4], 1.5, 1.5); disp(z)
Z = magic(4);
disp(interp2(Z, [1.5 2.5 3.2], [1.1 2.9 3.5]))
x = 0:3; y = 10:10:40;
disp(interp2(x, y, Z, 1.25, 25))
disp(interp2(x, y, Z, [0.5 1.5 2.5], [15; 35]))
[X, Y] = meshgrid(x, y);
disp(interp2(X, Y, Z, [0.2 2.8], [12 38]))
v = vecnorm([3 4; 6 8]); disp(v)
disp(vecnorm([3 4]))
x = null([1 1; 1 1]); disp(x')
o = orth([1 1; 1 1]); disp(o')
n = null([1 2 3; 2 4 6]); disp(size(n))
y = idivide(int32(7), int32(2)); disp(y)
disp(idivide(int32([7 -7]), int32(2), 'floor'))
disp(idivide(int32([7 -7]), int32(2), 'round'))
x = nchoosek(5, 2); y = nchoosek([1 2 3], 2); disp(x); disp(y)
disp(nchoosek(1:5, 3))
