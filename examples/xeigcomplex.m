% expm of complex matrices; [V, D] = eig of a complex matrix as LAPACK's zgeev (balancing, Hessenberg reduction, Schur vectors, back-substitution, normalization)
A = [1+2i, 0.5; -0.25i, 2-1i];
E = expm(A);
fprintf('%.12f %.12f\n', [real(E(:)) imag(E(:))]');
B = [0 1i; 1i 0] * 0.3;
disp(expm(B))
disp(expm(1i * pi))
A = [1+2i, 0.5, 0; -0.25i, 2-1i, 1; 0.3, 0.1i, -1];
[V, D] = eig(A);
fprintf('%.10f %.10f\n', [real(diag(D)) imag(diag(D))]');
fprintf('%.10f %.10f\n', [real(V(:)) imag(V(:))]');
E = V * diag(exp(diag(D))) / V;
F = expm(A);
fprintf('%d\n', norm(E - F) < 1e-12);
B = [1 0; 0 2] + 0i;  B(1,2) = 0;
[V, D] = eig(B); disp(V); disp(diag(D))
