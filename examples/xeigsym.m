% [V, D] = eig(A) uses the symmetric solver only for an exactly symmetric A, as Octave
% does: a matrix symmetric only to rounding gets the general solver's eigenvalue order
A = [4 1 2; 1 5 3; 2 3 9];
[V, D] = eig(A); disp(diag(D)')
B = A; B(2, 1) = 1 + 2^-50;
[V, D] = eig(B); disp(diag(D)')
C = [64.1067 51.4597 -39.4565; 51.4597 48.8164 -38.6383; -39.4565 -38.6383 34.0];
C(3, 1) = C(3, 1) * (1 + eps);
[V, D] = eig(C); disp(diag(D)')
