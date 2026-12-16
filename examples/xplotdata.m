% values computed only to be plotted (several outputs, reassigned, or plotted inside a
% loop that only draws) are not computed; x = x(:, k) makes a matrix a column;
% dlmread and csvread skip blank lines
p = [0 0; 0 1; 0.2 0.5; 0.3 0.6; 0.4 0.5; 0.6 0.3; 0.6 0.5; 1 0; 1 1];
[vx, vy] = voronoi(p(:,1), p(:,2));
plot(vx, vy, '-');
[vx, vy] = voronoi(p(:,1) + 1, p(:,2));
plot(vx, vy, '-');
nodes = [0 1 1 2 2];
[x, y] = treelayout(nodes);
for i = 1:length(x)
  text(x(i), y(i), 'a');
end
t = [1 5; 2 7; 3 9; 4 2];
t = t(:, 2);
c = histc(t, [0 3 6 10]);
disp(size(c)); disp(c')
d = dlmread('xdatablank.csv'); disp(d)
disp(size(csvread('xdatablank.csv')))
