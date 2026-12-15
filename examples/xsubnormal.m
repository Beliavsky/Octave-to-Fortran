% subnormal literals are exact (gfortran's reading of them is not); literals that underflow give 0 and ones that overflow Inf, as Octave reads them
x = 1.112536929253601E-308;
fprintf('%26.16e\n', x);
y = 4.9e-324; fprintf('%g\n', y);
z = -2.5e-320; fprintf('%g\n', z);
w = 1e-400; disp(w)
u = 1e400; disp(u)
v = [1e-310 2]; fprintf('%g ', v); fprintf('\n');
disp(realmin / 4 == 5.562684646268003e-309)
