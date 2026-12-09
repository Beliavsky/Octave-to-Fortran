% descriptive statistics
x = [2.5 3.1 4.7 1.2 5.5 3.3 2.8 4.1];
fprintf('n = %d\n', numel(x));
fprintf('mean = %.4f, median = %.4f\n', mean(x), median(x));
fprintf('std = %.4f, var = %.4f\n', std(x), var(x));
fprintf('min = %.1f, max = %.1f, range = %.1f\n', min(x), max(x), max(x) - min(x));
s = sort(x)
z = (x - mean(x)) / std(x);
fprintf('%7.3f', z); fprintf('\n');
X = [1 2; 3 4; 5 7];
mean(X)
std(X)
c = corr(x(1:4)', [1 2 3 5]')
p = polyfit(1:5, [2.1 3.9 6.2 7.8 10.1], 1)
yhat = polyval(p, 6)
