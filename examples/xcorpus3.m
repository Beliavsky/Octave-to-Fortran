% still more features found by translating John Burkardt's Octave codes
1;
function v = memory(i, v)
  % one persistent variable, shared by the function's specializations
  persistent saved;
  if i < 0
    v = saved;
  else
    saved = v;
  end
end
function dy = lorenz(t, y)
  dy = [10*(y(2)-y(1)); y(1)*(28-y(3))-y(2); y(1)*y(2)-8/3*y(3)];
end
function face = make_face(face, n)
  % a parameter passed as [] becomes a cell array
  if isempty(face)
    face{1} = 1:n;
  end
end

% 3-D arrays
d = zeros(2, 3, 2);
d(1, 2, 2) = 5.5;
d
f(1:2, 1:2, 1:3) = 0;
f(:, :, 2) = [1 2; 3 4];
g = f(:, :, 2)
disp(size(f))
% arrays grow when assigned past their end
a = zeros(3, 1);
for k = 1:5
  a(k) = k^2;
end
disp(a')
% persistent variables
memory(1, 7);
disp(memory(-1, []))
% ode45 and ode23 take Octave's steps
[t, y] = ode45(@lorenz, [0 10], [1; 1; 1]);
fprintf('%d %.8f\n', numel(t), y(end, 1));
[t, y] = ode23(@lorenz, [0 5], [1; 1; 1]);
fprintf('%d %.8f\n', numel(t), y(end, 1));
% least-squares division by a vector
u = 2 / [1; 2; 2]
c = make_face([], 3);
disp(c{1})
% printf stops at a conversion without data
fprintf('abc %d def|\n');
fprintf('|\n');
