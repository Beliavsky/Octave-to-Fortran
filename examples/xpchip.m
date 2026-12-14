% pchip and interp1 'pchip'/'cubic' as Octave (SLATEC's DPCHIM slopes)
y = pchip(1:4, [1 8 27 64], 2.5); fprintf('%.12f\n', y)
x = 0:5; v = [0 1 1 0 -1 3];
fprintf('%.12f ', pchip(x, v, [0.5 1.5 2.2 3.7 4.9 6])); fprintf('\n')
fprintf('%.12f ', interp1(x, v, [0.3 2.5 4.4], 'pchip')); fprintf('\n')
fprintf('%.12f ', interp1([0 1 3 7], [2 2 5 1], [0.5 2 5], 'cubic')); fprintf('\n')
fprintf('%.12f ', pchip([3 2 1], [9 4 1], [1.5 2.5])); fprintf('\n')
fprintf('%.12f\n', pchip([0 1], [1 3], 0.25))
