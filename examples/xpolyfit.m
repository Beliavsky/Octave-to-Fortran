% [p, S] and [p, S, mu] = polyfit(...), as Octave's polyfit.m; [q, r, k] = qr(v, 0)
x = 1:6; y = [1.1 3.9 9.2 15.8 25.1 36.2];
[p, S] = polyfit(x, y, 2);
fprintf('%.10f ', p); fprintf('\n');
fprintf('%.10f %d\n', S.normr, S.df);
disp(size(S.R)); disp(size(S.X)); fprintf('%.8f ', S.yf); fprintf('\n');
fprintf('%.8f ', S.C); fprintf('\n');
[p3, S3, mu] = polyfit(x, y, 1);
fprintf('%.10f ', p3, mu); fprintf('\n');
q = polyfit(x', y', 1); fprintf('%.10f ', q); fprintf('\n');
v = vander([1 2 3 4], 3);
[q, r, k] = qr(v, 0);
disp(size(q)); disp(k)
