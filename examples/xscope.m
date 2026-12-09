% global and persistent variables, varargin
1;
function n = counter()
  persistent count;
  if isempty(count)
    count = 0;
  end
  count = count + 1;
  n = count;
end
function add_to_total(x)
  global TOTAL
  TOTAL = TOTAL + x;
end
function s = sum_all(varargin)
  s = 0;
  for k = 1:nargin
    s = s + sum(varargin{k});
  end
end
function show_args(label, varargin)
  fprintf('%s got %d extra arguments\n', label, numel(varargin));
  if numel(varargin) > 0
    fprintf('  first extra: %g\n', varargin{1});
  end
end
global TOTAL
TOTAL = 0;
for k = 1:5
  add_to_total(k);
end
fprintf('TOTAL = %d\n', TOTAL);
for k = 1:3
  c = counter();
end
fprintf('counter called %d times\n', c);
fprintf('sum_all = %d\n', sum_all(1, [2 3], 4));
fprintf('sum_all = %d\n', sum_all(10));
show_args('a');
show_args('b', 7, 8);
