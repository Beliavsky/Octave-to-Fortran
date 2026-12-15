% [V, D] = eigs(A [, k [, sigma]]) as Octave's eigs.m does for small problems: eig, then the k eigenpairs sigma selects
A = [4 1 0 0; 1 3 1 0; 0 1 2 1; 0 0 1 1];
[V, D] = eigs(A, 2);
disp(diag(D)'); disp(abs(V))
[V, D] = eigs(A, 2, 'sm');
disp(diag(D)'); disp(abs(V))
[V, D] = eigs(A, 1, 2.9);
disp(diag(D)'); disp(abs(V))
[V, D] = eigs(A);
disp(size(V)); disp(diag(D)')
[V, D] = eigs(A, 3, 'SA'); disp(diag(D)')
